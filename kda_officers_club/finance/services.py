"""Financial operations. All are atomic and row-locked; finalised payments are
never modified except for their status via reversal/refund records."""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from audit import services as audit
from core.models import yearly_reference

from .models import Due, Payment, PaymentAdjustment, PaymentCategory


def get_category(code):
    try:
        return PaymentCategory.objects.get(code=code)
    except PaymentCategory.DoesNotExist:
        raise ValidationError(f"Payment category '{code}' is not configured. Run setup or add it in Settings.")


@transaction.atomic
def create_due(member, category_code=None, amount=None, description="", user=None, booking=None,
               membership_record=None, category=None, due_date=None):
    category = category or get_category(category_code)
    amount = Decimal(amount)
    if amount <= 0:
        raise ValidationError("Due amount must be greater than zero.")
    if member is None and booking is None:
        raise ValidationError("A due must belong to a member or to a booking.")
    due = Due.objects.create(
        reference=yearly_reference("DUE"), member=member, category=category, description=description[:255],
        amount=amount, booking=booking, membership_record=membership_record, created_by=user,
        due_date=due_date or timezone.localdate(),
    )
    audit.log("DUE_CREATED", obj=due, user=user,
              changes={"amount": amount, "member": member.member_id if member else f"Non-member: {booking.customer_name}"})
    return due


@transaction.atomic
def waive_due(due, user, reason):
    if not reason:
        raise ValidationError("A reason is required to waive a due.")
    due = Due.objects.select_for_update().get(pk=due.pk)
    if due.is_waived:
        raise ValidationError("This due is already waived.")
    due.is_waived = True
    due.waived_reason = reason
    due.waived_by = user
    due.save(update_fields=["is_waived", "waived_reason", "waived_by"])
    audit.log("DUE_WAIVED", obj=due, user=user, message=reason, changes={"balance_waived": due.amount - due.paid_amount})
    return due


def _validate_against_due(due, amount, exclude_payment=None):
    pending = due.payments.filter(status=Payment.PENDING)
    if exclude_payment:
        pending = pending.exclude(pk=exclude_payment.pk)
    pending_total = sum((p.amount for p in pending), Decimal("0"))
    available = due.balance - pending_total
    if due.is_waived:
        raise ValidationError("This due has been waived.")
    if amount > available:
        raise ValidationError(f"Amount exceeds the outstanding balance ({available:,.2f}) for {due.reference}.")
    if not due.category.allow_partial and amount != available:
        raise ValidationError(f"Partial payments are not permitted for {due.category.name}; the full balance ({available:,.2f}) is required.")


def _validate_against_booking(booking, amount):
    pending_total = sum((p.amount for p in booking.payments.filter(status=Payment.PENDING)), Decimal("0"))
    available = booking.balance - pending_total
    if amount > available:
        raise ValidationError(f"Amount exceeds the booking balance ({available:,.2f}).")


def record_payment(*, member, amount, category, method, user, idempotency_key, due=None, booking=None,
                   payment_date=None, reference_number="", remarks="", finalize=False):
    """`member` is None only for a payment against a non-member (public) booking."""
    amount = Decimal(amount)
    member_pk = member.pk if member is not None else None
    if amount <= 0:
        raise ValidationError("Payment amount must be greater than zero.")
    if not idempotency_key:
        raise ValidationError("Missing submission token; reload the form and try again.")
    if method.requires_reference and not reference_number.strip():
        raise ValidationError(f"A reference number is required for {method.name} payments.")
    if finalize and not user.has_perm("core.finalize_payment"):
        raise ValidationError("You are not authorised to finalise payments.")
    existing = Payment.objects.filter(idempotency_key=idempotency_key).first()
    if existing:
        return existing, False  # duplicate submission - return the original
    try:
        with transaction.atomic():
            if due is not None:
                due = Due.objects.select_for_update().get(pk=due.pk)
                if due.member_id != member_pk:
                    raise ValidationError("The selected due belongs to another member." if member_pk
                                          else "Select the member this payment is from.")
                _validate_against_due(due, amount)
                booking = booking or due.booking
            if booking is not None:
                from bookings.models import Booking
                booking = Booking.objects.select_for_update().get(pk=booking.pk)
                if booking.member_id != member_pk:
                    raise ValidationError("The booking belongs to another member." if member_pk and booking.member_id
                                          else "The payer does not match the booking's customer.")
                if booking.status in (Booking.CANCELLED, Booking.REJECTED):
                    raise ValidationError("Payments cannot be recorded against a cancelled or rejected booking.")
                _validate_against_booking(booking, amount)
            if member is None and booking is None:
                raise ValidationError("Select the member this payment is from.")
            payment = Payment.objects.create(
                transaction_id=yearly_reference("TXN", 6), member=member,
                member_name=member.full_name if member else booking.customer_name, due=due,
                booking=booking, category=category, method=method, amount=amount,
                payment_date=payment_date or timezone.localdate(), reference_number=reference_number.strip(),
                remarks=remarks, recorded_by=user, idempotency_key=idempotency_key, status=Payment.PENDING,
            )
            audit.log("PAYMENT_RECORDED", obj=payment, user=user,
                      changes={"amount": amount, "member": member.member_id if member else f"Non-member: {booking.customer_name}",
                               "category": category.name, "method": method.name})
            if finalize:
                payment = finalize_payment(payment, user)
            return payment, True
    except IntegrityError:
        existing = Payment.objects.filter(idempotency_key=idempotency_key).first()
        if existing:
            return existing, False
        raise


@transaction.atomic
def finalize_payment(payment, user):
    if not user.has_perm("core.finalize_payment"):
        raise ValidationError("You are not authorised to finalise payments.")
    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    if payment.status != Payment.PENDING:
        raise ValidationError("Only pending payments can be finalised.")
    if payment.due_id:
        _validate_against_due(Due.objects.select_for_update().get(pk=payment.due_id), payment.amount, exclude_payment=payment)
    payment.status = Payment.COMPLETED
    payment.receipt_number = yearly_reference("RCP", 6)
    payment.finalized_by = user
    payment.finalized_at = timezone.now()
    payment.save(update_fields=["status", "receipt_number", "finalized_by", "finalized_at"])
    audit.log("PAYMENT_FINALIZED", obj=payment, user=user, changes={"receipt": payment.receipt_number, "amount": payment.amount})
    return payment


@transaction.atomic
def cancel_pending_payment(payment, user, reason):
    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    if payment.status != Payment.PENDING:
        raise ValidationError("Only pending (not finalised) payments can be cancelled.")
    if not reason:
        raise ValidationError("A reason is required.")
    payment.status = Payment.CANCELLED
    payment.remarks = (payment.remarks + f"\n[Cancelled: {reason}]").strip()
    payment.save(update_fields=["status", "remarks"])
    audit.log("PAYMENT_CANCELLED", obj=payment, user=user, message=reason)
    return payment


@transaction.atomic
def reverse_payment(payment, user, reason):
    if not user.has_perm("core.reverse_payment"):
        raise ValidationError("You are not authorised to reverse payments.")
    if not (reason or "").strip():
        raise ValidationError("A reason is required for reversal.")
    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    if payment.status not in (Payment.COMPLETED,):
        raise ValidationError("Only completed payments without refunds can be reversed.")
    adj = PaymentAdjustment.objects.create(
        reference=yearly_reference("ADJ"), payment=payment, adjustment_type=PaymentAdjustment.REVERSAL,
        amount=payment.amount, reason=reason, performed_by=user)
    payment.status = Payment.REVERSED
    payment.save(update_fields=["status"])
    audit.log("PAYMENT_REVERSED", obj=payment, user=user, message=reason, changes={"adjustment": adj.reference, "amount": payment.amount})
    return adj


@transaction.atomic
def refund_payment(payment, user, amount, reason, method=None):
    if not user.has_perm("core.reverse_payment"):
        raise ValidationError("You are not authorised to issue refunds.")
    if not (reason or "").strip():
        raise ValidationError("A reason is required for a refund.")
    amount = Decimal(amount)
    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    if payment.status not in (Payment.COMPLETED, Payment.PARTIALLY_REFUNDED):
        raise ValidationError("Refunds can only be issued against completed payments.")
    refundable = payment.amount - payment.refunded_amount
    if amount <= 0 or amount > refundable:
        raise ValidationError(f"Refund amount must be between 0.01 and {refundable:,.2f}.")
    adj = PaymentAdjustment.objects.create(
        reference=yearly_reference("ADJ"), payment=payment, adjustment_type=PaymentAdjustment.REFUND,
        amount=amount, reason=reason, method=method, performed_by=user)
    payment.status = Payment.REFUNDED if amount == refundable else Payment.PARTIALLY_REFUNDED
    payment.save(update_fields=["status"])
    audit.log("PAYMENT_REFUNDED", obj=payment, user=user, message=reason, changes={"adjustment": adj.reference, "amount": amount})
    return adj


@transaction.atomic
def add_correction_note(payment, user, reason):
    adj = PaymentAdjustment.objects.create(
        reference=yearly_reference("ADJ"), payment=payment, adjustment_type=PaymentAdjustment.NOTE,
        amount=Decimal("0"), reason=reason, performed_by=user)
    audit.log("PAYMENT_NOTE", obj=payment, user=user, message=reason)
    return adj


def member_outstanding(member):
    return sum((d.balance for d in member.dues.filter(is_waived=False)), Decimal("0"))


def outstanding_dues_queryset():
    """Dues with balance > 0, computed in SQL for reports and the dashboard."""
    from django.db.models import DecimalField, F, OuterRef, Q, Subquery, Sum, Value
    from django.db.models.functions import Coalesce
    paid = (Payment.objects.filter(due=OuterRef("pk"), status__in=Payment.COUNTED_STATUSES)
            .values("due").annotate(s=Sum("amount")).values("s"))
    refunded = (PaymentAdjustment.objects.filter(payment__due=OuterRef("pk"), adjustment_type="REFUND",
                                                 payment__status__in=Payment.COUNTED_STATUSES)
                .values("payment__due").annotate(s=Sum("amount")).values("s"))
    dec = DecimalField(max_digits=14, decimal_places=2)
    return (Due.objects.filter(is_waived=False)
            .annotate(paid_sql=Coalesce(Subquery(paid, output_field=dec), Value(Decimal("0")), output_field=dec),
                      refunded_sql=Coalesce(Subquery(refunded, output_field=dec), Value(Decimal("0")), output_field=dec))
            .annotate(balance_sql=F("amount") - F("paid_sql") + F("refunded_sql"))
            .filter(balance_sql__gt=0))


def revenue_between(start, end):
    """Net revenue = finalised payments (by payment date) minus refunds (by refund date)."""
    from django.db.models import Sum
    gross = (Payment.objects.filter(status__in=Payment.COUNTED_STATUSES, payment_date__gte=start, payment_date__lte=end)
             .aggregate(s=Sum("amount"))["s"] or Decimal("0"))
    refunds = (PaymentAdjustment.objects.filter(adjustment_type="REFUND", adjustment_date__gte=start, adjustment_date__lte=end)
               .aggregate(s=Sum("amount"))["s"] or Decimal("0"))
    return gross - refunds
