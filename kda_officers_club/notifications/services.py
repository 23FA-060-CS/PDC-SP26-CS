"""Internal notification centre. System alerts are generated idempotently
(dedupe_key) by `refresh_system_notifications`, which runs from the daily
`run_daily_tasks` command and opportunistically (at most hourly) on dashboard load."""
from datetime import timedelta

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef, Q
from django.urls import reverse
from django.utils import timezone

from .models import Notification, NotificationRead


def user_caps(user):
    if user.is_superuser:
        from django.contrib.auth.models import Permission
        return list(Permission.objects.filter(content_type__app_label="core").values_list("codename", flat=True))
    return [p.split(".", 1)[1] for p in user.get_all_permissions() if p.startswith("core.")]


def visible_for(user):
    caps = user_caps(user)
    return Notification.objects.filter(
        Q(recipient=user) | Q(recipient__isnull=True, audience_cap="") | Q(recipient__isnull=True, audience_cap__in=caps)
    ).annotate(is_read=Exists(NotificationRead.objects.filter(notification=OuterRef("pk"), user=user)))


def unread_count_for(user):
    return visible_for(user).filter(is_read=False).count()


def mark_read(user, notifications):
    for n in notifications:
        NotificationRead.objects.get_or_create(notification=n, user=user)


def notify(title, message="", level=Notification.INFO, category="SYSTEM", link="", recipient=None, audience_cap="",
           dedupe_key=None, created_by=None):
    if dedupe_key and Notification.objects.filter(dedupe_key=dedupe_key).exists():
        return None
    try:
        with transaction.atomic():
            return Notification.objects.create(title=title[:200], message=message, level=level, category=category,
                                               link=link, recipient=recipient, audience_cap=audience_cap,
                                               dedupe_key=dedupe_key, created_by=created_by)
    except IntegrityError:
        return None


def refresh_system_notifications(force=False):
    if not force and cache.get("notif_refresh_lock"):
        return 0
    cache.set("notif_refresh_lock", 1, 3600)
    from bookings.models import Booking
    from core.models import ClubSettings
    from facilities.models import MaintenanceRecord
    from finance.services import outstanding_dues_queryset
    from members.models import Member

    cfg = ClubSettings.load()
    today = timezone.localdate()
    created = 0
    base = Member.objects.not_archived()

    # Membership expiry thresholds (e.g. 30/15/7 days)
    windows = cfg.expiry_alert_day_list
    for m in base.expiring_within(max(windows), today):
        days = (m.membership_expiry - today).days
        bucket = min(w for w in windows if days <= w)
        if notify(f"Membership of {m.full_name} ({m.member_id}) expires in {days} day(s)",
                  f"Expiry date: {m.membership_expiry:%d %b %Y}. Bucket: {bucket} days.",
                  level="warning" if bucket > 7 else "danger", category="RENEWAL",
                  link=reverse("members:detail", args=[m.pk]), audience_cap="manage_memberships",
                  dedupe_key=f"expiry:{m.pk}:{m.membership_expiry}:{bucket}"):
            created += 1
    for m in base.effective_expired(today).filter(status=Member.ACTIVE):
        if notify(f"Membership expired: {m.full_name} ({m.member_id})",
                  f"Expired on {m.membership_expiry:%d %b %Y}. Renew or mark as expired.", level="danger",
                  category="EXPIRY", link=reverse("members:detail", args=[m.pk]), audience_cap="manage_memberships",
                  dedupe_key=f"expired:{m.pk}:{m.membership_expiry}"):
            created += 1
    # Pending applications (one summary per day)
    pending = base.filter(status=Member.PENDING).count()
    if pending and notify(f"{pending} membership application(s) awaiting approval", "", level="info",
                          category="APPLICATION", link=reverse("memberships:applications"),
                          audience_cap="approve_applications", dedupe_key=f"applications:{today}"):
        created += 1
    # Pending booking approvals
    for b in Booking.objects.filter(status=Booking.PENDING).select_related("facility", "member"):
        if notify(f"Booking {b.reference} awaiting approval",
                  f"{b.facility.name} on {timezone.localtime(b.start):%d %b %Y %H:%M} for {b.customer_display}",
                  category="BOOKING_APPROVAL", link=reverse("bookings:detail", args=[b.pk]),
                  audience_cap="approve_bookings", dedupe_key=f"booking-pending:{b.pk}"):
            created += 1
    # Booking reminders
    horizon = timezone.now() + timedelta(days=cfg.booking_reminder_days)
    for b in Booking.objects.filter(status=Booking.CONFIRMED, start__gte=timezone.now(), start__lte=horizon).select_related("facility", "member"):
        if notify(f"Upcoming booking {b.reference}: {b.facility.name}",
                  f"{timezone.localtime(b.start):%a %d %b %H:%M} - {b.customer_display}. Balance: {b.balance:,.2f}",
                  category="BOOKING_REMINDER", link=reverse("bookings:detail", args=[b.pk]),
                  audience_cap="view_bookings", dedupe_key=f"booking-reminder:{b.pk}:{b.start:%Y%m%d%H%M}"):
            created += 1
    # Outstanding dues older than threshold
    cutoff = today - timedelta(days=cfg.dues_alert_days)
    overdue = outstanding_dues_queryset().filter(due_date__lte=cutoff)
    count = overdue.count()
    if count and notify(f"{count} due(s) outstanding for more than {cfg.dues_alert_days} days",
                        "Review the Outstanding Dues report.", level="warning", category="DUES",
                        link=reverse("reports:outstanding_dues"), audience_cap="view_finance",
                        dedupe_key=f"dues:{today}"):
        created += 1
    # Maintenance
    soon = timezone.now() + timedelta(days=3)
    for mr in MaintenanceRecord.objects.filter(start_at__lte=soon, end_at__gte=timezone.now()).exclude(status="DONE").select_related("facility"):
        if notify(f"Maintenance: {mr.facility.name} - {mr.title}",
                  f"{timezone.localtime(mr.start_at):%d %b %H:%M} to {timezone.localtime(mr.end_at):%d %b %H:%M}",
                  level="warning", category="MAINTENANCE", link=reverse("facilities:detail", args=[mr.facility_id]),
                  audience_cap="view_bookings", dedupe_key=f"maintenance:{mr.pk}"):
            created += 1
    return created
