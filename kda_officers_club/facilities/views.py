from django.contrib import messages
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from audit import services as audit
from bookings.models import Booking
from core.permissions import require_cap

from .forms import FacilityForm, FacilityTypeForm, MaintenanceForm
from .models import Facility, FacilityType, MaintenanceRecord


@require_cap("view_bookings")
def facility_list(request):
    qs = Facility.objects.select_related("facility_type").annotate(
        upcoming=Count("bookings", filter=Q(bookings__status__in=Booking.ACTIVE_STATUSES, bookings__start__gte=timezone.now())))
    if request.GET.get("type"):
        qs = qs.filter(facility_type_id=request.GET["type"])
    if request.GET.get("status"):
        qs = qs.filter(status=request.GET["status"])
    return render(request, "facilities/list.html", {"facilities": qs, "types": FacilityType.objects.all(),
                                                    "statuses": Facility.STATUS_CHOICES})


@require_cap("view_bookings")
def facility_detail(request, pk):
    f = get_object_or_404(Facility.objects.select_related("facility_type"), pk=pk)
    bookings = f.bookings.select_related("member").order_by("-start")[:30]
    return render(request, "facilities/detail.html", {
        "f": f, "bookings": bookings, "maintenance": f.maintenance_records.select_related("created_by")[:20],
        "maintenance_form": MaintenanceForm()})


@require_cap("manage_facilities")
def facility_edit(request, pk=None):
    obj = get_object_or_404(Facility, pk=pk) if pk else None
    before = audit.snapshot(obj) if obj else {}
    form = FacilityForm(request.POST or None, request.FILES or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        audit.log("FACILITY_CREATED" if not obj else "FACILITY_UPDATED", obj=saved, changes=audit.diff(before, audit.snapshot(saved)))
        messages.success(request, "Facility saved.")
        return redirect("facilities:detail", pk=saved.pk)
    return render(request, "facilities/form.html", {"form": form, "obj": obj})


@require_cap("manage_facilities")
@require_POST
def facility_status(request, pk):
    f = get_object_or_404(Facility, pk=pk)
    new = request.POST.get("status")
    if new in dict(Facility.STATUS_CHOICES):
        old = f.status
        f.status = new
        f.save(update_fields=["status", "updated_at"])
        audit.log("FACILITY_STATUS_CHANGED", obj=f, changes={"status": {"from": old, "to": new}})
        if new == Facility.MAINTENANCE:
            from notifications.services import notify
            notify(f"{f.name} placed under maintenance", f.maintenance_info, level="warning", category="MAINTENANCE",
                   audience_cap="view_bookings", link=f"/facilities/{f.pk}/", created_by=request.user)
        messages.success(request, f"Status changed to {f.get_status_display()}.")
    return redirect("facilities:detail", pk=pk)


@require_cap("manage_facilities")
def maintenance_edit(request, pk, mpk=None):
    f = get_object_or_404(Facility, pk=pk)
    obj = get_object_or_404(MaintenanceRecord, pk=mpk, facility=f) if mpk else None
    form = MaintenanceForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        m = form.save(commit=False)
        m.facility = f
        if not obj:
            m.created_by = request.user
        m.save()
        audit.log("MAINTENANCE_SAVED", obj=f, changes={"maintenance": m.title, "status": m.status})
        clashes = Booking.objects.filter(facility=f, status__in=Booking.ACTIVE_STATUSES, start__lt=m.end_at, end__gt=m.start_at)
        if clashes.exists() and m.blocks_bookings and m.status != "DONE":
            messages.warning(request, "Existing bookings overlap this maintenance window: " + ", ".join(b.reference for b in clashes))
        messages.success(request, "Maintenance record saved.")
        return redirect("facilities:detail", pk=pk)
    return render(request, "memberships/simple_form.html", {"form": form, "title": f"Maintenance - {f.name}", "obj": obj,
                                                            "back_url": f"/facilities/{f.pk}/"})


@require_cap("manage_facilities")
def type_edit(request, pk=None):
    obj = get_object_or_404(FacilityType, pk=pk) if pk else None
    form = FacilityTypeForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        audit.log("CONFIG_FACILITY_TYPE_SAVED", obj=saved)
        messages.success(request, "Facility type saved.")
        return redirect("facilities:types")
    return render(request, "memberships/simple_form.html", {"form": form, "title": "Facility / Booking Type", "obj": obj,
                                                            "back": "facilities:types"})


@require_cap("view_bookings")
def type_list(request):
    return render(request, "facilities/types.html", {"types": FacilityType.objects.annotate(n=Count("facilities"))})
