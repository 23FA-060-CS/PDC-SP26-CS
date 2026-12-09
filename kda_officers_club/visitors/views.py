from datetime import timedelta

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from audit import services as audit
from core.models import yearly_reference
from core.permissions import require_cap
from members.models import MemberCheckIn

from .forms import CheckInForm, VisitForm
from .models import Visit, Visitor


@require_cap("view_visitors")
def visit_list(request):
    qs = Visit.objects.select_related("visitor", "visiting_member", "recorded_by")
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(visitor__full_name__icontains=q) | Q(visitor__phone__icontains=q) | Q(visitor__cnic__icontains=q)
                       | Q(pass_number__icontains=q) | Q(visiting_member__member_id__icontains=q) | Q(visiting_member__full_name__icontains=q))
    state = request.GET.get("state")
    if state == "inside":
        qs = qs.filter(exit_at__isnull=True)
    d1, d2 = request.GET.get("from"), request.GET.get("to")
    if d1:
        qs = qs.filter(entry_at__date__gte=d1)
    if d2:
        qs = qs.filter(entry_at__date__lte=d2)
    today = timezone.localdate()
    stats = {"today": Visit.objects.filter(entry_at__date=today).count(),
             "inside": Visit.objects.filter(exit_at__isnull=True).count(),
             "members_in": MemberCheckIn.objects.filter(check_out_at__isnull=True, check_in_at__date=today).count()}
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    return render(request, "visitors/list.html", {"page": page, "q": q, "stats": stats, "form": VisitForm()})


@require_cap("manage_visitors")
def visit_create(request):
    form = VisitForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        with transaction.atomic():
            visitor = None
            if d["cnic"]:
                visitor = Visitor.objects.filter(cnic=d["cnic"]).first()
            if not visitor:
                visitor = Visitor.objects.filter(phone=d["phone"], full_name__iexact=d["full_name"]).first()
            if not visitor:
                visitor = Visitor.objects.create(full_name=d["full_name"], phone=d["phone"], cnic=d["cnic"])
            elif d["cnic"] and not visitor.cnic:
                visitor.cnic = d["cnic"]
                visitor.save(update_fields=["cnic"])
            visit = Visit.objects.create(visitor=visitor, visiting_member=d["visiting_member"], purpose=d["purpose"],
                                         pass_number=yearly_reference("VP"), vehicle_number=d["vehicle_number"],
                                         remarks=d["remarks"], recorded_by=request.user)
            audit.log("VISITOR_ENTRY", obj=visit, changes={"visitor": visitor.full_name, "pass": visit.pass_number})
        messages.success(request, f"Visitor registered. Pass {visit.pass_number} issued.")
        return redirect("visitors:detail", pk=visit.pk)
    return render(request, "visitors/form.html", {"form": form})


@require_cap("view_visitors")
def visit_detail(request, pk):
    v = get_object_or_404(Visit.objects.select_related("visitor", "visiting_member", "recorded_by", "exit_recorded_by"), pk=pk)
    history = v.visitor.visits.exclude(pk=v.pk).select_related("visiting_member")[:20]
    return render(request, "visitors/detail.html", {"v": v, "history": history})


@require_cap("manage_visitors")
@require_POST
def visit_exit(request, pk):
    v = get_object_or_404(Visit, pk=pk)
    if v.exit_at:
        messages.info(request, "Exit already recorded.")
    else:
        v.exit_at = timezone.now()
        v.exit_recorded_by = request.user
        v.save(update_fields=["exit_at", "exit_recorded_by"])
        audit.log("VISITOR_EXIT", obj=v)
        messages.success(request, f"Exit recorded for {v.visitor.full_name}.")
    return redirect(request.POST.get("next") or "visitors:list")


@require_cap("view_visitors")
def visit_pass(request, pk):
    v = get_object_or_404(Visit.objects.select_related("visitor", "visiting_member"), pk=pk)
    return render(request, "visitors/pass.html", {"v": v})


@require_cap("view_visitors")
def visitor_history(request, visitor_pk):
    visitor = get_object_or_404(Visitor, pk=visitor_pk)
    return render(request, "visitors/history.html", {"visitor": visitor, "visits": visitor.visits.select_related("visiting_member")})


@require_cap("manage_visitors")
def checkin(request):
    form = CheckInForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        m = form.cleaned_data["member"]
        if m.effective_status != m.ACTIVE:
            messages.warning(request, f"Note: membership status of {m.full_name} is '{m.effective_status_label}'.")
        ci = MemberCheckIn.objects.create(member=m, guests_count=form.cleaned_data["guests_count"],
                                          remarks=form.cleaned_data["remarks"], recorded_by=request.user)
        audit.log("MEMBER_CHECKIN", obj=m, changes={"guests": ci.guests_count})
        messages.success(request, f"{m.full_name} checked in.")
        return redirect("visitors:checkin")
    today = timezone.localdate()
    recent = MemberCheckIn.objects.filter(check_in_at__date=today).select_related("member")
    return render(request, "visitors/checkin.html", {"form": form, "recent": recent})


@require_cap("manage_visitors")
@require_POST
def checkout(request, pk):
    ci = get_object_or_404(MemberCheckIn, pk=pk)
    if not ci.check_out_at:
        ci.check_out_at = timezone.now()
        ci.save(update_fields=["check_out_at"])
    return redirect("visitors:checkin")


@require_cap("manage_settings")
@require_POST
def purge_old(request):
    from core.models import ClubSettings
    days = ClubSettings.load().visitor_retention_days
    cutoff = timezone.now() - timedelta(days=days)
    old = Visit.objects.filter(entry_at__lt=cutoff, exit_at__isnull=False)
    n = old.count()
    old.delete()
    Visitor.objects.annotate(n=Count("visits")).filter(n=0).delete()
    audit.log("VISITOR_RECORDS_PURGED", message=f"{n} visit records older than {days} days purged per retention policy")
    messages.success(request, f"{n} visitor records older than {days} days purged.")
    return redirect("visitors:list")
