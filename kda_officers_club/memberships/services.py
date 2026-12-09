"""Membership lifecycle business logic. Every operation is atomic, writes an
immutable MembershipRecord and an audit log entry. Nothing here runs on a
timer: status changes only happen through an authorised staff action."""
import calendar
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from audit import services as audit
from core.models import ClubSettings, Counter

from .models import MembershipPlan, MembershipRecord


def add_months(d: date, months: int) -> date:
    m = d.month - 1 + months
    y = d.year + m // 12
    m = m % 12 + 1
    day = min(d.day, calendar.monthrange(y, m)[1])
    return date(y, m, day)


def compute_expiry(plan, start):
    if plan is None:
        return None
    months = plan.months
    if months is None:
        return None
    return add_months(start, months) - timedelta(days=1)


def generate_member_id():
    from members.models import Member
    cfg = ClubSettings.load()
    while True:
        n = Counter.next("member_id")
        candidate = f"{cfg.member_id_prefix}-{n:0{cfg.member_id_digits}d}"
        if not Member.objects.filter(member_id=candidate).exists():
            return candidate


def _record(member, action, user, previous_status, plan=None, start=None, end=None, fee=Decimal("0"), reason="",
            previous_expiry=None):
    plan = plan or member.plan
    return MembershipRecord.objects.create(
        member=member, action=action, category=member.category, plan=plan,
        plan_name=str(plan) if plan else "", start_date=start, end_date=end,
        previous_status=previous_status, new_status=member.status, previous_expiry=previous_expiry,
        fee_amount=fee or Decimal("0"), reason=reason or "", performed_by=user,
    )


def _create_fee_due(member, code, amount, description, user, record=None, due_date=None):
    if not amount or amount <= 0:
        return None
    from finance.services import create_due
    return create_due(member=member, category_code=code, amount=amount, description=description, user=user,
                      membership_record=record, due_date=due_date)


@transaction.atomic
def register_member(member, user, activate=False, start_date=None, charge_fees=True, reason=""):
    """Saves a new member. As an application (PENDING) unless `activate` is set
    by a user with approval permission."""
    if not member.member_id:
        member.member_id = generate_member_id()
    member.created_by = user
    member.status = member.PENDING
    member.save()
    rec = _record(member, MembershipRecord.REGISTERED, user, "", reason=reason or "Application registered")
    audit.log("MEMBER_REGISTERED", obj=member, user=user, changes={"status": member.status})
    if activate:
        approve_application(member, user, start_date=start_date, charge_fees=charge_fees)
    return member


@transaction.atomic
def approve_application(member, user, start_date=None, charge_fees=True, reason=""):
    member = type(member).objects.select_for_update().get(pk=member.pk)
    if member.status != member.PENDING:
        raise ValidationError("Only pending applications can be approved.")
    if not member.plan:
        raise ValidationError("Assign a membership plan before approving.")
    prev = member.status
    start = start_date or timezone.localdate()
    member.status = member.ACTIVE
    member.membership_start = start
    member.membership_expiry = compute_expiry(member.plan, start)
    member.save(update_fields=["status", "membership_start", "membership_expiry", "updated_at"])
    fee = (member.plan.registration_fee or 0) + (member.plan.membership_fee or 0)
    rec = _record(member, MembershipRecord.APPROVED, user, prev, start=start, end=member.membership_expiry, fee=fee,
                  reason=reason or "Application approved and membership activated")
    if charge_fees:
        _create_fee_due(member, "REGISTRATION", member.plan.registration_fee, f"Registration fee - {member.plan.name}", user, rec, start)
        code = "MONTHLY" if member.plan.plan_type == MembershipPlan.MONTHLY else "MEMBERSHIP"
        _create_fee_due(member, code, member.plan.membership_fee, f"Membership fee - {member.plan.name}", user, rec, start)
    audit.log("APPLICATION_APPROVED", obj=member, user=user,
              changes={"status": {"from": prev, "to": member.status}, "expiry": member.membership_expiry})
    return member


@transaction.atomic
def reject_application(member, user, reason):
    if not reason:
        raise ValidationError("A reason is required.")
    member = type(member).objects.select_for_update().get(pk=member.pk)
    if member.status != member.PENDING:
        raise ValidationError("Only pending applications can be rejected.")
    prev = member.status
    member.status = member.REJECTED
    member.save(update_fields=["status", "updated_at"])
    _record(member, MembershipRecord.REJECTED, user, prev, reason=reason)
    audit.log("APPLICATION_REJECTED", obj=member, user=user, message=reason)
    return member


@transaction.atomic
def renew_membership(member, user, plan=None, start_date=None, charge_fee=True, reason=""):
    member = type(member).objects.select_for_update().get(pk=member.pk)
    if member.status not in (member.ACTIVE, member.EXPIRED):
        raise ValidationError("Only active or expired memberships can be renewed. Reinstate suspended memberships first.")
    plan = plan or member.plan
    if not plan:
        raise ValidationError("Select a membership plan for renewal.")
    if plan.plan_type == MembershipPlan.LIFETIME and member.membership_expiry is None and member.plan_id == plan.id:
        raise ValidationError("Lifetime memberships do not require renewal.")
    today = timezone.localdate()
    prev_status, prev_expiry = member.effective_status, member.membership_expiry
    if start_date:
        start = start_date
    elif member.membership_expiry and member.membership_expiry >= today:
        start = member.membership_expiry + timedelta(days=1)  # continuous renewal
    else:
        start = today
    member.plan = plan
    member.category = plan.category
    member.status = member.ACTIVE
    if not member.membership_start:
        member.membership_start = start
    member.membership_expiry = compute_expiry(plan, start)
    member.save()
    fee = plan.renewal_fee or Decimal("0")
    rec = _record(member, MembershipRecord.RENEWED, user, prev_status, plan=plan, start=start,
                  end=member.membership_expiry, fee=fee, reason=reason, previous_expiry=prev_expiry)
    if charge_fee:
        _create_fee_due(member, "RENEWAL", fee, f"Renewal fee - {plan.name} ({start:%d %b %Y})", user, rec, min(start, today))
    audit.log("MEMBERSHIP_RENEWED", obj=member, user=user,
              changes={"expiry": {"from": prev_expiry, "to": member.membership_expiry}, "plan": str(plan)})
    return member


def _transition(member, user, allowed_from, new_status, action, reason, require_reason=True):
    if require_reason and not (reason or "").strip():
        raise ValidationError("A reason is required for this action.")
    member = type(member).objects.select_for_update().get(pk=member.pk)
    if member.status not in allowed_from:
        raise ValidationError(f"This action is not allowed for a membership with status '{member.get_status_display()}'.")
    prev = member.status
    member.status = new_status
    member.save(update_fields=["status", "updated_at"])
    _record(member, action, user, prev, start=member.membership_start, end=member.membership_expiry, reason=reason)
    audit.log(f"MEMBERSHIP_{action}", obj=member, user=user, changes={"status": {"from": prev, "to": new_status}}, message=reason or "")
    return member


@transaction.atomic
def suspend_membership(member, user, reason):
    return _transition(member, user, (member.ACTIVE, member.EXPIRED), member.SUSPENDED, MembershipRecord.SUSPENDED, reason)


@transaction.atomic
def reinstate_membership(member, user, reason):
    return _transition(member, user, (member.SUSPENDED,), member.ACTIVE, MembershipRecord.REINSTATED, reason)


@transaction.atomic
def cancel_membership(member, user, reason):
    return _transition(member, user, (member.ACTIVE, member.EXPIRED, member.SUSPENDED, member.PENDING), member.CANCELLED,
                       MembershipRecord.CANCELLED, reason)


@transaction.atomic
def activate_membership(member, user, reason):
    """Re-activate a cancelled membership (does not change the expiry date)."""
    return _transition(member, user, (member.CANCELLED,), member.ACTIVE, MembershipRecord.ACTIVATED, reason)


@transaction.atomic
def expire_membership(member, user, reason=""):
    """Formally mark a date-expired membership as EXPIRED (authorised action)."""
    m = type(member).objects.get(pk=member.pk)
    if not (m.status == m.ACTIVE and m.membership_expiry and m.membership_expiry < timezone.localdate()):
        raise ValidationError("Only memberships whose expiry date has passed can be marked expired.")
    return _transition(member, user, (member.ACTIVE,), member.EXPIRED, MembershipRecord.EXPIRED,
                       reason or "Expiry date passed", require_reason=False)


@transaction.atomic
def bulk_mark_expired(user, today=None):
    from members.models import Member
    count = 0
    for m in Member.objects.not_archived().effective_expired(today).filter(status=Member.ACTIVE):
        expire_membership(m, user)
        count += 1
    return count
