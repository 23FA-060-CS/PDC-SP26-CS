from datetime import timedelta

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from audit import services as audit
from core.forms import ReasonForm
from core.models import ClubSettings
from core.permissions import require_cap
from members.models import Member

from . import services
from .forms import ApproveForm, CategoryForm, PlanForm, RenewForm
from .models import MembershipCategory, MembershipPlan, MembershipRecord


@require_cap("view_members")
def overview(request):
    today = timezone.localdate()
    base = Member.objects.not_archived()
    stats = {
        "active": base.effective_active(today).count(),
        "expired": base.effective_expired(today).count(),
        "suspended": base.filter(status=Member.SUSPENDED).count(),
        "pending": base.filter(status=Member.PENDING).count(),
        "cancelled": base.filter(status=Member.CANCELLED).count(),
        "lifetime": base.effective_active(today).filter(membership_expiry__isnull=True).count(),
    }
    categories = MembershipCategory.objects.annotate(
        n=Count("members", filter=Q(members__is_archived=False))).order_by("name")
    plans = MembershipPlan.objects.select_related("category").annotate(n=Count("members", filter=Q(members__is_archived=False)))
    recent = MembershipRecord.objects.select_related("member", "performed_by")[:12]
    return render(request, "memberships/overview.html",
                  {"stats": stats, "categories": categories, "plans": plans, "recent": recent})


@require_cap("view_members")
def expiry_tracking(request):
    today = timezone.localdate()
    cfg = ClubSettings.load()
    base = Member.objects.not_archived().select_related("category", "plan")
    windows = sorted(cfg.expiry_alert_day_list)
    buckets = []
    lower = 0
    for w in windows:
        qs = base.filter(status=Member.ACTIVE, membership_expiry__gte=today + timedelta(days=lower),
                         membership_expiry__lte=today + timedelta(days=w)).order_by("membership_expiry")
        buckets.append({"label": f"Expiring in {lower}-{w} days" if lower else f"Expiring within {w} days", "days": w, "members": qs})
        lower = w + 1
    expired = base.effective_expired(today).order_by("membership_expiry")
    return render(request, "memberships/expiry.html", {"buckets": buckets, "expired": expired, "today": today})


@require_cap("manage_memberships")
@require_POST
def bulk_mark_expired(request):
    n = services.bulk_mark_expired(request.user)
    messages.success(request, f"{n} membership(s) formally marked as expired.")
    return redirect("memberships:expiry")


@require_cap("view_members")
def history(request):
    qs = MembershipRecord.objects.select_related("member", "plan", "performed_by")
    action = request.GET.get("action")
    if action:
        qs = qs.filter(action=action)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(member__member_id__icontains=q) | Q(member__full_name__icontains=q))
    d1, d2 = request.GET.get("from"), request.GET.get("to")
    if d1:
        qs = qs.filter(created_at__date__gte=d1)
    if d2:
        qs = qs.filter(created_at__date__lte=d2)
    page = Paginator(qs, 30).get_page(request.GET.get("page"))
    return render(request, "memberships/history.html", {"page": page, "actions": MembershipRecord.ACTION_CHOICES})


@require_cap("view_members")
def applications(request):
    qs = Member.objects.not_archived().filter(status=Member.PENDING).select_related("category", "plan").order_by("registration_date")
    return render(request, "memberships/applications.html", {"applications": qs, "approve_form": ApproveForm(), "reason_form": ReasonForm()})


@require_cap("approve_applications")
@require_POST
def approve(request, pk):
    member = get_object_or_404(Member, pk=pk)
    form = ApproveForm(request.POST)
    if form.is_valid():
        try:
            services.approve_application(member, request.user, start_date=form.cleaned_data["start_date"],
                                         charge_fees=form.cleaned_data["charge_fees"], reason=form.cleaned_data["reason"])
            messages.success(request, f"Application of {member.full_name} approved. Membership is now active.")
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
    return redirect(request.POST.get("next") or "memberships:applications")


@require_cap("approve_applications")
@require_POST
def reject(request, pk):
    member = get_object_or_404(Member, pk=pk)
    form = ReasonForm(request.POST)
    try:
        if not form.is_valid():
            raise ValidationError("A reason is required.")
        services.reject_application(member, request.user, form.cleaned_data["reason"])
        messages.success(request, "Application rejected.")
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))
    return redirect(request.POST.get("next") or "memberships:applications")


@require_cap("manage_memberships")
@require_POST
def renew(request, pk):
    member = get_object_or_404(Member, pk=pk)
    form = RenewForm(request.POST, member=member)
    if form.is_valid():
        try:
            services.renew_membership(member, request.user, plan=form.cleaned_data["plan"],
                                      start_date=form.cleaned_data["start_date"], charge_fee=form.cleaned_data["charge_fee"],
                                      reason=form.cleaned_data["reason"])
            member.refresh_from_db()
            exp = member.membership_expiry.strftime("%d %b %Y") if member.membership_expiry else "Lifetime"
            messages.success(request, f"Membership renewed. New expiry: {exp}.")
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
    else:
        messages.error(request, "Please select a valid plan.")
    return redirect(f"/members/{pk}/?tab=membership")


ACTIONS = {
    "suspend": services.suspend_membership,
    "reinstate": services.reinstate_membership,
    "cancel": services.cancel_membership,
    "activate": services.activate_membership,
    "expire": services.expire_membership,
}


@require_cap("manage_memberships")
@require_POST
def lifecycle_action(request, pk, action):
    member = get_object_or_404(Member, pk=pk)
    fn = ACTIONS.get(action)
    if not fn:
        messages.error(request, "Unknown action.")
        return redirect("members:detail", pk=pk)
    if member.is_archived:
        messages.error(request, "Restore the archived member first.")
        return redirect("members:detail", pk=pk)
    reason = request.POST.get("reason", "").strip()
    try:
        fn(member, request.user, reason)
        messages.success(request, f"Membership {action} completed.")
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))
    return redirect(f"/members/{pk}/?tab=membership")


# ---------------------------------------------------------------- Configuration
@require_cap("view_members")
def category_list(request):
    cats = MembershipCategory.objects.annotate(n=Count("members"), plan_count=Count("plans", distinct=True))
    return render(request, "memberships/category_list.html", {"categories": cats})


@require_cap("manage_membership_config")
def category_edit(request, pk=None):
    obj = get_object_or_404(MembershipCategory, pk=pk) if pk else None
    before = audit.snapshot(obj) if obj else {}
    form = CategoryForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        audit.log("CONFIG_CATEGORY_SAVED", obj=saved, changes=audit.diff(before, audit.snapshot(saved)))
        messages.success(request, "Membership category saved.")
        return redirect("memberships:category_list")
    return render(request, "memberships/simple_form.html",
                  {"form": form, "title": "Membership Category", "obj": obj, "back": "memberships:category_list"})


@require_cap("view_members")
def plan_list(request):
    plans = MembershipPlan.objects.select_related("category").annotate(n=Count("members"))
    return render(request, "memberships/plan_list.html", {"plans": plans})


@require_cap("manage_membership_config")
def plan_edit(request, pk=None):
    obj = get_object_or_404(MembershipPlan, pk=pk) if pk else None
    before = audit.snapshot(obj) if obj else {}
    form = PlanForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        audit.log("CONFIG_PLAN_SAVED", obj=saved, changes=audit.diff(before, audit.snapshot(saved)))
        messages.success(request, "Membership plan saved. Existing members keep their recorded history; new fees apply to future dues.")
        return redirect("memberships:plan_list")
    return render(request, "memberships/simple_form.html",
                  {"form": form, "title": "Membership Plan", "obj": obj, "back": "memberships:plan_list"})
