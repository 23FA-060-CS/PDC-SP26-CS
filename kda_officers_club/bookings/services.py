"""Booking business rules and double-booking prevention.

Overlap safety has three layers:
 1. Facility row lock (SELECT ... FOR UPDATE) serialises booking writes per facility.
 2. Application check including setup/cleanup buffers against CONFIRMED bookings.
 3. PostgreSQL exclusion constraint (booking_no_confirmed_overlap) as the final guarantee.
"""
import math
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from audit import services as audit
from core.models import yearly_reference
from core.validators import clean_person_name, clean_pk_mobile
from facilities.models import Facility, MaintenanceRecord

from .models import Booking, BookingHistory


@dataclass
class RuleCheck:
    conflicts: list = field(default_factory=list)       # hard errors, never overridable
    violations: list = field(default_factory=list)      # policy restrictions, overridable with reason
    warnings: list = field(default_factory=list)        # informational

    @property
    def ok(self):
        return not self.conflicts and not self.violations


def calculate_charges(facility, start, end):
    if facility.charge_amount <= 0:
        return Decimal("0")
    seconds = max((end - start).total_seconds(), 0)
    if facility.charge_unit == Facility.PER_HOUR:
        units = math.ceil(seconds / 3600)
    elif facility.charge_unit == Facility.PER_DAY:
        units = max(1, math.ceil(seconds / 86400))
    else:
        units = 1
    return (facility.charge_amount * units).quantize(Decimal("0.01"))


def find_conflicts(facility, start, end, exclude_pk=None, statuses=(Booking.CONFIRMED,)):
    gap = timedelta(minutes=facility.setup_buffer_minutes + facility.cleanup_buffer_minutes)
    qs = Booking.objects.filter(facility=facility, status__in=statuses, start__lt=end + gap, end__gt=start - gap)
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    return qs.select_related("member")


def check_rules(facility, start, end, guests=0, member=None, exclude_pk=None, now=None, customer_type=Booking.MEMBER):
    now = now or timezone.now()
    r = RuleCheck()
    if customer_type == Booking.NON_MEMBER and facility.members_only:
        # Facility policy, configured per facility; it cannot be overridden on an individual booking.
        r.conflicts.append(f"{facility.name} accepts members only. Non-member bookings are not allowed for this facility.")
    if end <= start:
        r.conflicts.append("End time must be after the start time.")
        return r
    for b in find_conflicts(facility, start, end, exclude_pk):
        lt = timezone.localtime
        r.conflicts.append(
            f"Overlaps confirmed booking {b.reference} ({lt(b.start):%d %b %Y %H:%M} - {lt(b.end):%d %b %H:%M})"
            + (f" including {facility.setup_buffer_minutes + facility.cleanup_buffer_minutes} min setup/cleanup buffer" if
               facility.setup_buffer_minutes + facility.cleanup_buffer_minutes else "") + ".")
    for b in find_conflicts(facility, start, end, exclude_pk, statuses=(Booking.PENDING,)):
        r.warnings.append(f"Another pending request ({b.reference}) exists for this time slot; only one can be approved.")
    if facility.status != Facility.AVAILABLE:
        r.violations.append(f"Facility is currently '{facility.get_status_display()}'.")
    blocks = MaintenanceRecord.objects.filter(facility=facility, blocks_bookings=True, start_at__lt=end, end_at__gt=start).exclude(status=MaintenanceRecord.DONE)
    for m in blocks:
        r.violations.append(f"Scheduled maintenance: {m.title} ({timezone.localtime(m.start_at):%d %b %H:%M} - {timezone.localtime(m.end_at):%d %b %H:%M}).")
    if start < now - timedelta(minutes=5):
        r.violations.append("Booking starts in the past.")
    elif facility.min_advance_hours and start < now + timedelta(hours=facility.min_advance_hours):
        r.violations.append(f"Requires at least {facility.min_advance_hours} hours advance notice.")
    if facility.max_advance_days and start > now + timedelta(days=facility.max_advance_days):
        r.violations.append(f"Bookings can only be made up to {facility.max_advance_days} days ahead.")
    minutes = (end - start).total_seconds() / 60
    if facility.min_duration_minutes and minutes < facility.min_duration_minutes:
        r.violations.append(f"Minimum duration is {facility.min_duration_minutes} minutes.")
    if facility.max_duration_hours and minutes > facility.max_duration_hours * 60:
        r.violations.append(f"Maximum duration is {facility.max_duration_hours} hours.")
    if facility.opening_time and facility.closing_time:
        ls, le = timezone.localtime(start), timezone.localtime(end)
        if ls.date() != le.date() or ls.time() < facility.opening_time or le.time() > facility.closing_time:
            r.violations.append(f"Outside operating hours ({facility.opening_time:%H:%M} - {facility.closing_time:%H:%M}).")
    if facility.capacity and guests and guests > facility.capacity:
        r.violations.append(f"Guests ({guests}) exceed facility capacity ({facility.capacity}).")
    if member is not None:
        if member.is_archived:
            r.conflicts.append("Member record is archived.")
        elif member.effective_status != member.ACTIVE and facility.members_only:
            r.violations.append(f"Member status is '{member.effective_status_label}'.")
    return r


def _history(booking, action, user, reason="", **details):
    BookingHistory.objects.create(booking=booking, action=action, reason=reason or "", performed_by=user,
                                  details={k: str(v) for k, v in details.items()})


def _enforce(check, user, override_reason):
    if check.conflicts:
        raise ValidationError(check.conflicts)
    if check.violations:
        if not override_reason:
            raise ValidationError(check.violations + ["An authorised manager may override these restrictions with a documented reason."])
        if not user.has_perm("core.override_booking_rules"):
            raise ValidationError(check.violations + ["You are not authorised to override booking restrictions."])
        return True
    return False


def _sync_due(booking, user):
    from finance.models import Due
    from finance.services import create_due
    due = booking.dues.first()
    if booking.charges > 0 and due is None:
        create_due(member=booking.member, category_code="BOOKING", amount=booking.charges, booking=booking, user=user,
                   description=f"Booking {booking.reference} - {booking.facility.name}",
                   due_date=timezone.localtime(booking.start).date())
    elif due is not None and due.amount != booking.charges and not due.is_waived:
        if booking.charges < due.paid_amount:
            raise ValidationError(f"Charges cannot be lower than the amount already paid ({due.paid_amount:,.2f}). Issue a refund first.")
        old = due.amount
        if booking.charges <= 0:
            Due.objects.filter(pk=due.pk).update(is_waived=True, waived_reason="Booking charges set to zero", waived_by=user)
        else:
            Due.objects.filter(pk=due.pk).update(amount=booking.charges)
        audit.log("DUE_AMOUNT_CHANGED", obj=due, user=user, changes={"amount": {"from": old, "to": booking.charges}})


def _save_with_constraint(booking, **kw):
    try:
        with transaction.atomic():
            booking.save(**kw)
    except IntegrityError as e:
        if "booking_no_confirmed_overlap" in str(e):
            raise ValidationError("This time slot was just confirmed for another booking. Please choose another time.")
        raise


def clean_customer(customer_type, member, customer_name, contact_number):
    """Validate who the booking is for. Returns (member, customer_name, contact_number)."""
    if customer_type == Booking.NON_MEMBER:
        errors = {}
        try:
            customer_name = clean_person_name(customer_name)
        except ValidationError as e:
            errors["customer_name"] = e.messages
        try:
            contact_number = clean_pk_mobile(contact_number, required=True)
        except ValidationError as e:
            errors["contact_number"] = e.messages
        if errors:
            raise ValidationError(errors)
        return None, customer_name, contact_number
    if customer_type != Booking.MEMBER:
        raise ValidationError("Choose whether the booking is for a member or a non-member.")
    if member is None:
        raise ValidationError({"member": ["Select the member this booking is for."]})
    return member, "", contact_number or member.mobile


@transaction.atomic
def create_booking(*, facility, member=None, start, end, user, guests=0, event_type="", charges=None, contact_number="",
                   additional_requirements="", override_reason="", customer_type=Booking.MEMBER, customer_name=""):
    member, customer_name, contact_number = clean_customer(customer_type, member, customer_name, contact_number)
    facility = Facility.objects.select_for_update().get(pk=facility.pk)
    check = check_rules(facility, start, end, guests, member, customer_type=customer_type)
    overridden = _enforce(check, user, override_reason)
    booking = Booking(
        reference=yearly_reference("BKG"), facility=facility, customer_type=customer_type, member=member,
        customer_name=customer_name, start=start, end=end, guests=guests or 0,
        event_type=event_type, contact_number=contact_number,
        charges=calculate_charges(facility, start, end) if charges is None else Decimal(charges),
        additional_requirements=additional_requirements, handled_by=user,
        status=Booking.PENDING if facility.requires_approval else Booking.CONFIRMED,
    )
    if overridden:
        booking.override_reason = override_reason
        booking.overridden_by = user
    _save_with_constraint(booking)
    _history(booking, "CREATED", user, override_reason if overridden else "", status=booking.status, charges=booking.charges)
    _sync_due(booking, user)
    audit.log("BOOKING_CREATED", obj=booking, user=user,
              changes={"facility": facility.name, "customer_type": booking.get_customer_type_display(),
                       "member": member.member_id if member else "", "customer": booking.customer_display,
                       "contact": contact_number, "start": start, "end": end,
                       "status": booking.status, "override": override_reason if overridden else ""})
    return booking, check


@transaction.atomic
def update_booking(booking, user, *, start, end, guests, event_type, charges, contact_number, additional_requirements,
                   override_reason="", action="UPDATED", reason="", customer_name=None):
    booking = Booking.objects.select_for_update().get(pk=booking.pk)
    if booking.status not in Booking.ACTIVE_STATUSES:
        raise ValidationError("Only pending or confirmed bookings can be changed.")
    facility = Facility.objects.select_for_update().get(pk=booking.facility_id)
    before = audit.snapshot(booking, ["start", "end", "guests", "event_type", "charges", "contact_number", "customer_name",
                                      "additional_requirements"])
    if not booking.is_member_booking:
        # Non-member details stay mandatory and strictly validated on every edit.
        _, customer_name, contact_number = clean_customer(
            Booking.NON_MEMBER, None, booking.customer_name if customer_name is None else customer_name, contact_number)
        booking.customer_name = customer_name
    if start != booking.start or end != booking.end or guests != booking.guests:
        check = check_rules(facility, start, end, guests, booking.member, exclude_pk=booking.pk,
                            customer_type=booking.customer_type)
        if overridden := _enforce(check, user, override_reason):
            booking.override_reason = override_reason
            booking.overridden_by = user
    booking.start, booking.end, booking.guests = start, end, guests or 0
    booking.event_type, booking.contact_number = event_type, contact_number
    booking.additional_requirements = additional_requirements
    booking.charges = Decimal(charges)
    booking.reminder_sent = False if "start" in audit.diff(before, audit.snapshot(booking, before.keys())) else booking.reminder_sent
    _save_with_constraint(booking)
    changes = audit.diff(before, audit.snapshot(booking, before.keys()))
    _sync_due(booking, user)
    _history(booking, action, user, reason or override_reason, **{k: f"{v['from']} -> {v['to']}" for k, v in changes.items()})
    audit.log("BOOKING_RESCHEDULED" if action == "RESCHEDULED" else "BOOKING_UPDATED", obj=booking, user=user, changes=changes, message=reason)
    return booking


@transaction.atomic
def approve_booking(booking, user, reason="", override_reason=""):
    booking = Booking.objects.select_for_update().get(pk=booking.pk)
    if booking.status != Booking.PENDING:
        raise ValidationError("Only pending bookings can be approved.")
    facility = Facility.objects.select_for_update().get(pk=booking.facility_id)
    check = check_rules(facility, booking.start, booking.end, booking.guests, booking.member, exclude_pk=booking.pk,
                        now=booking.created_at,  # notice rules judged at request time
                        customer_type=booking.customer_type)
    if _enforce(check, user, override_reason or booking.override_reason):
        if override_reason:
            booking.override_reason = override_reason
            booking.overridden_by = user
    booking.status = Booking.CONFIRMED
    booking.decided_by, booking.decided_at, booking.decision_reason = user, timezone.now(), reason
    _save_with_constraint(booking)
    _history(booking, "APPROVED", user, reason)
    audit.log("BOOKING_APPROVED", obj=booking, user=user, message=reason)
    return booking


@transaction.atomic
def reject_booking(booking, user, reason):
    if not reason:
        raise ValidationError("A reason is required to reject a booking.")
    booking = Booking.objects.select_for_update().get(pk=booking.pk)
    if booking.status != Booking.PENDING:
        raise ValidationError("Only pending bookings can be rejected.")
    booking.status = Booking.REJECTED
    booking.decided_by, booking.decided_at, booking.decision_reason = user, timezone.now(), reason
    booking.save()
    _close_due(booking, user, f"Booking rejected: {reason}")
    _history(booking, "REJECTED", user, reason)
    audit.log("BOOKING_REJECTED", obj=booking, user=user, message=reason)
    return booking


def _close_due(booking, user, reason):
    from finance.models import Due
    for due in booking.dues.filter(is_waived=False):
        if due.balance > 0:
            Due.objects.filter(pk=due.pk).update(is_waived=True, waived_reason=reason, waived_by=user)
            audit.log("DUE_WAIVED", obj=due, user=user, message=reason)


@transaction.atomic
def cancel_booking(booking, user, reason):
    if not reason:
        raise ValidationError("A reason is required to cancel a booking.")
    booking = Booking.objects.select_for_update().get(pk=booking.pk)
    if booking.status not in Booking.ACTIVE_STATUSES:
        raise ValidationError("Only pending or confirmed bookings can be cancelled.")
    prev = booking.status
    booking.status = Booking.CANCELLED
    booking.decision_reason = reason
    booking.decided_by, booking.decided_at = user, timezone.now()
    booking.save()
    _close_due(booking, user, f"Booking cancelled: {reason}")
    _history(booking, "CANCELLED", user, reason, previous_status=prev, paid=booking.paid_amount)
    audit.log("BOOKING_CANCELLED", obj=booking, user=user, message=reason,
              changes={"status": {"from": prev, "to": Booking.CANCELLED}, "paid_to_date": booking.paid_amount})
    return booking


@transaction.atomic
def complete_booking(booking, user):
    booking = Booking.objects.select_for_update().get(pk=booking.pk)
    if booking.status != Booking.CONFIRMED:
        raise ValidationError("Only confirmed bookings can be marked completed.")
    if booking.end > timezone.now():
        raise ValidationError("A booking can only be completed after it ends.")
    booking.status = Booking.COMPLETED
    booking.save(update_fields=["status", "updated_at"])
    _history(booking, "COMPLETED", user)
    audit.log("BOOKING_COMPLETED", obj=booking, user=user)
    return booking
