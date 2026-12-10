from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q, Sum
from django.utils import timezone


class PaymentCategory(models.Model):
    name = models.CharField(max_length=80, unique=True)
    code = models.CharField(max_length=20, unique=True)
    allow_partial = models.BooleanField(default=True, help_text="Allow partial payments against dues of this category.")
    is_active = models.BooleanField(default=True)
    is_system = models.BooleanField(default=False, help_text="Used by automated workflows; cannot be deactivated.")

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "payment categories"

    def __str__(self):
        return self.name


class PaymentMethod(models.Model):
    name = models.CharField(max_length=50, unique=True)
    requires_reference = models.BooleanField(default=False, help_text="Cheque/transfer number required.")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Due(models.Model):
    """An amount owed by a member (fee, renewal, booking charge...). Outstanding
    balance = amount - net finalised payments allocated to it."""

    reference = models.CharField(max_length=30, unique=True)
    # Blank only for charges of non-member (public) bookings, which are tied to the booking instead.
    member = models.ForeignKey("members.Member", null=True, blank=True, on_delete=models.PROTECT, related_name="dues")
    category = models.ForeignKey(PaymentCategory, on_delete=models.PROTECT, related_name="dues")
    description = models.CharField(max_length=255)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    due_date = models.DateField(default=timezone.localdate)
    booking = models.ForeignKey("bookings.Booking", null=True, blank=True, on_delete=models.PROTECT, related_name="dues")
    membership_record = models.ForeignKey("memberships.MembershipRecord", null=True, blank=True, on_delete=models.PROTECT, related_name="dues")
    is_waived = models.BooleanField(default=False)
    waived_reason = models.TextField(blank=True)
    waived_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-due_date", "-id"]
        constraints = [models.CheckConstraint(condition=Q(member__isnull=False) | Q(booking__isnull=False),
                                              name="due_has_member_or_booking")]

    def __str__(self):
        return f"{self.reference} {self.description}"

    @property
    def payer_name(self):
        if self.member_id:
            return self.member.full_name
        return self.booking.customer_name if self.booking_id else ""

    @property
    def payer_ref(self):
        return self.member.member_id if self.member_id else "Non-member"

    @property
    def paid_amount(self):
        paid = self.payments.filter(status__in=Payment.COUNTED_STATUSES).aggregate(s=Sum("amount"))["s"] or Decimal("0")
        refunded = PaymentAdjustment.objects.filter(payment__due=self, adjustment_type=PaymentAdjustment.REFUND,
                                                    payment__status__in=Payment.COUNTED_STATUSES).aggregate(s=Sum("amount"))["s"] or Decimal("0")
        return paid - refunded

    @property
    def pending_amount(self):
        return self.payments.filter(status=Payment.PENDING).aggregate(s=Sum("amount"))["s"] or Decimal("0")

    @property
    def balance(self):
        if self.is_waived:
            return Decimal("0")
        return max(self.amount - self.paid_amount, Decimal("0"))

    @property
    def status(self):
        if self.is_waived:
            return "WAIVED"
        paid = self.paid_amount
        if paid >= self.amount:
            return "PAID"
        if paid > 0:
            return "PARTIAL"
        return "UNPAID"


class Payment(models.Model):
    PENDING, COMPLETED, PARTIALLY_REFUNDED, REFUNDED, REVERSED = "PENDING", "COMPLETED", "PARTIALLY_REFUNDED", "REFUNDED", "REVERSED"
    CANCELLED = "CANCELLED"
    STATUS_CHOICES = [(PENDING, "Pending finalisation"), (COMPLETED, "Completed"),
                      (PARTIALLY_REFUNDED, "Partially refunded"), (REFUNDED, "Refunded"),
                      (REVERSED, "Reversed"), (CANCELLED, "Cancelled (not finalised)")]
    COUNTED_STATUSES = (COMPLETED, PARTIALLY_REFUNDED, REFUNDED)

    transaction_id = models.CharField(max_length=30, unique=True)
    receipt_number = models.CharField(max_length=30, unique=True, null=True, blank=True)
    # Blank only for payments against non-member (public) bookings; member_name then holds the customer's name.
    member = models.ForeignKey("members.Member", null=True, blank=True, on_delete=models.PROTECT, related_name="payments")
    member_name = models.CharField(max_length=150)  # snapshot at time of payment
    due = models.ForeignKey(Due, null=True, blank=True, on_delete=models.PROTECT, related_name="payments")
    booking = models.ForeignKey("bookings.Booking", null=True, blank=True, on_delete=models.PROTECT, related_name="payments")
    category = models.ForeignKey(PaymentCategory, on_delete=models.PROTECT, related_name="payments")
    method = models.ForeignKey(PaymentMethod, on_delete=models.PROTECT, related_name="payments")
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    payment_date = models.DateField(default=timezone.localdate, db_index=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=PENDING, db_index=True)
    reference_number = models.CharField(max_length=80, blank=True, help_text="Cheque / bank transfer reference")
    remarks = models.TextField(blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="payments_recorded")
    recorded_at = models.DateTimeField(auto_now_add=True)
    finalized_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="payments_finalized")
    finalized_at = models.DateTimeField(null=True, blank=True)
    idempotency_key = models.CharField(max_length=64, unique=True, help_text="Prevents duplicate submissions")

    class Meta:
        ordering = ["-payment_date", "-id"]
        indexes = [models.Index(fields=["member", "payment_date"]), models.Index(fields=["status", "payment_date"])]
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="payment_amount_positive"),
                       models.CheckConstraint(condition=Q(member__isnull=False) | Q(booking__isnull=False),
                                              name="payment_has_member_or_booking")]

    def __str__(self):
        return f"{self.transaction_id} ({self.amount})"

    @property
    def payer_ref(self):
        """Member ID, or 'Non-member' for payments against public bookings."""
        return self.member.member_id if self.member_id else "Non-member"

    @property
    def is_final(self):
        return self.status != self.PENDING

    @property
    def refunded_amount(self):
        return self.adjustments.filter(adjustment_type=PaymentAdjustment.REFUND).aggregate(s=Sum("amount"))["s"] or Decimal("0")

    @property
    def net_amount(self):
        if self.status in (self.REVERSED, self.CANCELLED, self.PENDING):
            return Decimal("0")
        return self.amount - self.refunded_amount


class PaymentAdjustment(models.Model):
    """Corrections are separate records; finalised payments are never edited."""

    REVERSAL, REFUND, NOTE = "REVERSAL", "REFUND", "NOTE"
    TYPE_CHOICES = [(REVERSAL, "Reversal (entry made in error)"), (REFUND, "Refund to member"),
                    (NOTE, "Correction note")]

    reference = models.CharField(max_length=30, unique=True)
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="adjustments")
    adjustment_type = models.CharField(max_length=10, choices=TYPE_CHOICES)
    amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"), validators=[MinValueValidator(0)])
    reason = models.TextField()
    method = models.ForeignKey(PaymentMethod, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    adjustment_date = models.DateField(default=timezone.localdate, db_index=True)
    performed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if self.pk:
            raise PermissionError("Payment adjustments are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Payment adjustments cannot be deleted.")

    def __str__(self):
        return f"{self.reference} {self.adjustment_type}"
