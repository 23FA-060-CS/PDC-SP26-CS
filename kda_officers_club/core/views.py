import json
from datetime import timedelta
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate, TruncMonth
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone

from audit import services as audit
from audit.models import AuditLog
from bookings.models import Booking
from finance.models import Payment, PaymentAdjustment
from finance.services import outstanding_dues_queryset, revenue_between
from members.models import Member

from .forms import StyledFormMixin
from .models import ClubSettings
from .permissions import has_cap, require_cap


def _month_starts(n=12):
    today = timezone.localdate().replace(day=1)
    months = []
    y, m = today.year, today.month
    for _ in range(n):
        months.append(today.replace(year=y, month=m))
        m -= 1
        if m == 0:
            m, y = 12, y - 1
    return list(reversed(months))


@login_required
def dashboard(request):
    from notifications.services import refresh_system_notifications
    refresh_system_notifications()
    user = request.user
    today = timezone.localdate()
    month_start = today.replace(day=1)
    ctx = {"today": today}
    months = _month_starts(12)
    labels = [m.strftime("%b %y") for m in months]
    charts = {"labels": labels}

    if has_cap(user, "view_members"):
        base = Member.objects.not_archived()
        ctx["stats_members"] = {
            "total": base.exclude(status__in=[Member.REJECTED]).count(),
            "active": base.effective_active(today).count(),
            "expired": base.effective_expired(today).count(),
            "expiring": base.expiring_within(30, today).count(),
            "pending": base.filter(status=Member.PENDING).count(),
            "suspended": base.filter(status=Member.SUSPENDED).count(),
        }
        regs = dict(base.filter(registration_date__gte=months[0]).annotate(m=TruncMonth("registration_date"))
                    .values_list("m").annotate(n=Count("id")).values_list("m", "n"))
        charts["registrations"] = [regs.get(m, 0) for m in months]
        s = ctx["stats_members"]
        charts["status"] = {"labels": ["Active", "Expired", "Suspended", "Pending", "Cancelled"],
                            "data": [s["active"], s["expired"], s["suspended"], s["pending"], base.filter(status=Member.CANCELLED).count()]}
        ctx["recent_members"] = base.select_related("category").order_by("-created_at")[:6]
        ctx["upcoming_expiry"] = base.expiring_within(30, today).select_related("category").order_by("membership_expiry")[:6]
        ctx["pending_apps"] = base.filter(status=Member.PENDING).select_related("category").order_by("registration_date")[:6]

    if has_cap(user, "view_finance"):
        ctx["stats_finance"] = {
            "month_revenue": revenue_between(month_start, today),
            "today_revenue": revenue_between(today, today),
            "outstanding": outstanding_dues_queryset().aggregate(s=Sum("balance_sql"))["s"] or Decimal("0"),
            "pending_payments": Payment.objects.filter(status=Payment.PENDING).count(),
        }
        rev = dict(Payment.objects.filter(status__in=Payment.COUNTED_STATUSES, payment_date__gte=months[0])
                   .annotate(m=TruncMonth("payment_date")).values("m").annotate(s=Sum("amount")).values_list("m", "s"))
        ref = dict(PaymentAdjustment.objects.filter(adjustment_type="REFUND", adjustment_date__gte=months[0])
                   .annotate(m=TruncMonth("adjustment_date")).values("m").annotate(s=Sum("amount")).values_list("m", "s"))
        charts["revenue"] = [float((rev.get(m) or 0) - (ref.get(m) or 0)) for m in months]
        start30 = today - timedelta(days=29)
        daily = dict(Payment.objects.filter(status__in=Payment.COUNTED_STATUSES, payment_date__gte=start30)
                     .values("payment_date").annotate(s=Sum("amount")).values_list("payment_date", "s"))
        by_method = list(Payment.objects.filter(status__in=Payment.COUNTED_STATUSES, payment_date__gte=start30)
                         .values("method__name").annotate(s=Sum("amount")).order_by("-s"))
        charts["collections"] = {"labels": [(start30 + timedelta(days=i)).strftime("%d %b") for i in range(30)],
                                 "data": [float(daily.get(start30 + timedelta(days=i)) or 0) for i in range(30)],
                                 "methods": [{"label": r["method__name"], "value": float(r["s"])} for r in by_method]}
        ctx["recent_payments"] = Payment.objects.select_related("member", "category").exclude(status=Payment.CANCELLED)[:6]

    if has_cap(user, "view_bookings"):
        ctx["stats_bookings"] = {
            "total": Booking.objects.count(),
            "pending": Booking.objects.filter(status=Booking.PENDING).count(),
            "upcoming": Booking.objects.filter(status=Booking.CONFIRMED, start__gte=timezone.now()).count(),
            "today": Booking.objects.filter(status=Booking.CONFIRMED, start__date__lte=today, end__date__gte=today).count(),
        }
        bstat = dict(Booking.objects.filter(start__date__gte=months[0]).values("status").annotate(n=Count("id")).values_list("status", "n"))
        by_month = {}
        for row in (Booking.objects.filter(start__date__gte=months[0]).exclude(status__in=[Booking.CANCELLED, Booking.REJECTED])
                    .annotate(m=TruncMonth("start")).values("m").annotate(n=Count("id"))):
            by_month[timezone.localtime(row["m"]).date().replace(day=1) if hasattr(row["m"], "hour") else row["m"]] = row["n"]
        charts["bookings"] = {"months": [by_month.get(m, 0) for m in months],
                              "status_labels": [l for k, l in Booking.STATUS_CHOICES],
                              "status_data": [bstat.get(k, 0) for k, l in Booking.STATUS_CHOICES]}
        ctx["upcoming_bookings"] = Booking.objects.filter(status__in=Booking.ACTIVE_STATUSES, end__gte=timezone.now()) \
            .select_related("facility", "member").order_by("start")[:6]

    if has_cap(user, "view_audit"):
        ctx["recent_activity"] = AuditLog.objects.select_related("user")[:8]
    else:
        ctx["recent_activity"] = AuditLog.objects.filter(user=user)[:8]
    ctx["charts"] = charts
    return render(request, "core/dashboard.html", ctx)


@login_required
def global_search(request):
    q = request.GET.get("q", "").strip()
    results = {}
    if len(q) >= 2:
        user = request.user
        if has_cap(user, "view_members"):
            cond = Q(member_id__icontains=q) | Q(full_name__icontains=q) | Q(mobile__icontains=q) | Q(alt_mobile__icontains=q)
            digits = "".join(c for c in q if c.isdigit())
            if len(digits) == 13:
                cond |= Q(cnic=f"{digits[:5]}-{digits[5:12]}-{digits[12]}")
            elif has_cap(user, "view_sensitive") and len(digits) >= 5:
                cond |= Q(cnic__icontains=q)
            results["members"] = Member.objects.filter(cond).select_related("category")[:25]
        if has_cap(user, "view_bookings"):
            results["bookings"] = Booking.objects.filter(Q(reference__icontains=q) | Q(member__member_id__iexact=q)
                                                         | Q(customer_name__icontains=q) | Q(contact_number=q)) \
                .select_related("facility", "member")[:25]
        if has_cap(user, "view_finance"):
            results["payments"] = Payment.objects.filter(Q(transaction_id__icontains=q) | Q(receipt_number__icontains=q)
                                                         | Q(reference_number__iexact=q)).select_related("member", "category")[:25]
        if has_cap(user, "view_visitors"):
            from visitors.models import Visit
            results["visits"] = Visit.objects.filter(Q(pass_number__icontains=q) | Q(visitor__full_name__icontains=q)
                                                     | Q(visitor__phone__icontains=q)).select_related("visitor")[:15]
        total = sum(len(v) for v in results.values())
        if total == 1:
            for key, items in results.items():
                if items:
                    obj = items[0]
                    url = {"members": "members:detail", "bookings": "bookings:detail", "payments": "finance:payment_detail",
                           "visits": "visitors:detail"}[key]
                    return redirect(url, pk=obj.pk)
    return render(request, "core/search.html", {"q": q, "results": results,
                                                "total": sum(len(v) for v in results.values())})


@login_required
def member_lookup(request):
    """Autocomplete for member ID inputs."""
    if not has_cap(request.user, "view_members", "record_payment", "manage_bookings", "manage_visitors", any_of=True):
        return JsonResponse({"results": []})
    q = request.GET.get("q", "").strip()
    if len(q) < 2:
        return JsonResponse({"results": []})
    qs = Member.objects.not_archived().filter(Q(member_id__icontains=q) | Q(full_name__icontains=q) | Q(mobile__icontains=q))[:10]
    return JsonResponse({"results": [{"value": f"{m.member_id} - {m.full_name}", "status": m.effective_status_label,
                                      "mobile": m.mobile} for m in qs]})


class SettingsForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = ClubSettings
        exclude = ["updated_at"]
        widgets = {"card_accent_color": forms.TextInput(attrs={"type": "color"})}


@require_cap("manage_settings")
def settings_view(request):
    obj = ClubSettings.load()
    before = audit.snapshot(obj)
    form = SettingsForm(request.POST or None, request.FILES or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        audit.log("SETTINGS_CHANGED", obj=saved, changes=audit.diff(before, audit.snapshot(saved)))
        messages.success(request, "Settings saved.")
        return redirect("core:settings")
    return render(request, "core/settings.html", {"form": form})


@login_required
def settings_hub(request):
    return render(request, "core/settings_hub.html")


def handler403(request, exception=None):
    return render(request, "errors/403.html", status=403)


def handler404(request, exception=None):
    return render(request, "errors/404.html", status=404)


def handler500(request):
    return render(request, "errors/500.html", status=500)
