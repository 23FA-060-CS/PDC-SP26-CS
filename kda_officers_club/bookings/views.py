import calendar as pycal
from datetime import date, datetime, time, timedelta

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from audit import services as audit
from core.exports import export_response
from core.forms import ReasonForm
from core.permissions import require_cap
from facilities.models import Facility
from members.models import Member

from . import services
from .forms import BookingFilterForm, BookingForm, combine
from .models import Booking

SORTS = {"start", "-start", "reference", "-reference", "charges", "-charges", "status", "-status", "facility__name", "-facility__name"}


def filtered_bookings(request):
    form = BookingFilterForm(request.GET or None)
    qs = Booking.objects.select_related("facility", "facility__facility_type", "member", "handled_by")
    if form.is_valid():
        d = form.cleaned_data
        if d["q"]:
            q = d["q"].strip()
            qs = qs.filter(Q(reference__icontains=q) | Q(member__member_id__icontains=q) | Q(member__full_name__icontains=q)
                           | Q(customer_name__icontains=q) | Q(contact_number__icontains=q) | Q(event_type__icontains=q))
        if d["date_from"]:
            qs = qs.filter(end__gte=combine(d["date_from"], time.min))
        if d["date_to"]:
            qs = qs.filter(start__lte=combine(d["date_to"], time.max))
        if d["facility"]:
            qs = qs.filter(facility=d["facility"])
        if d["facility_type"]:
            qs = qs.filter(facility__facility_type=d["facility_type"])
        if d["status"]:
            qs = qs.filter(status=d["status"])
        if d["customer_type"]:
            qs = qs.filter(customer_type=d["customer_type"])
    sort = request.GET.get("sort")
    return form, qs.order_by(sort if sort in SORTS else "-start")


@require_cap("view_bookings")
def booking_list(request):
    form, qs = filtered_bookings(request)
    fmt = request.GET.get("export")
    if fmt:
        headers = ["Reference", "Facility", "Customer type", "Member ID", "Customer", "Contact", "Start", "End", "Guests", "Event",
                   "Charges", "Paid", "Balance", "Payment", "Status"]
        rows = ([b.reference, b.facility.name, b.get_customer_type_display(), b.member.member_id if b.member_id else "",
                 b.customer_display, b.contact_number, b.start, b.end,
                 b.guests, b.event_type, b.charges, b.paid_amount, b.balance, b.payment_status, b.get_status_display()] for b in qs)
        resp = export_response(fmt, f"bookings_{timezone.localdate()}", headers, rows, "Bookings")
        if resp:
            return resp
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    return render(request, "bookings/list.html", {"form": form, "page": page,
                                                  "pending": Booking.objects.filter(status=Booking.PENDING).count()})


def _form_errors(form, e):
    """Show service-level errors beside the matching field where there is one."""
    if hasattr(e, "error_dict"):
        for name, errs in e.message_dict.items():
            form.add_error(name if name in form.fields else None, errs)
    else:
        for msg in e.messages:
            form.add_error(None, msg)


def _initial_from_get(request):
    initial = {"guests": 0}
    if request.GET.get("facility"):
        initial["facility"] = request.GET["facility"]
    if request.GET.get("date"):
        initial["booking_date"] = request.GET["date"]
    if request.GET.get("member"):
        m = Member.objects.filter(pk=request.GET["member"]).first()
        if m:
            initial["member"] = f"{m.member_id} - {m.full_name}"
    return initial


@require_cap("manage_bookings")
def booking_create(request):
    form = BookingForm(request.POST or None, user=request.user, initial=_initial_from_get(request))
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            booking, check = services.create_booking(
                facility=d["facility"], member=d["member"], start=d["start"], end=d["end"], user=request.user,
                customer_type=d["customer_type"], customer_name=d.get("customer_name", ""),
                guests=d["guests"], event_type=d["event_type"], charges=d["charges"], contact_number=d["contact_number"],
                additional_requirements=d["additional_requirements"], override_reason=d.get("override_reason", ""))
        except ValidationError as e:
            _form_errors(form, e)
        else:
            for w in check.warnings:
                messages.warning(request, w)
            messages.success(request, f"Booking {booking.reference} created ({booking.get_status_display()}).")
            return redirect("bookings:detail", pk=booking.pk)
    return render(request, "bookings/form.html", {"form": form, "creating": True})


@require_cap("manage_bookings")
def booking_edit(request, pk, reschedule=False):
    b = get_object_or_404(Booking.objects.select_related("facility", "member"), pk=pk)
    if b.status not in Booking.ACTIVE_STATUSES:
        messages.error(request, "Only pending or confirmed bookings can be changed.")
        return redirect("bookings:detail", pk=pk)
    ls, le = timezone.localtime(b.start), timezone.localtime(b.end)
    initial = {"facility": b.facility_id, "customer_type": b.customer_type, "customer_name": b.customer_name,
               "member": f"{b.member.member_id} - {b.member.full_name}" if b.member_id else "",
               "booking_date": ls.date(), "start_time": ls.time(), "end_date": le.date() if le.date() != ls.date() else None,
               "end_time": le.time(), "guests": b.guests, "event_type": b.event_type, "contact_number": b.contact_number,
               "charges": b.charges, "additional_requirements": b.additional_requirements}
    form = BookingForm(request.POST or None, booking=b, user=request.user, initial=initial)
    if reschedule and "reschedule_reason" not in form.fields:
        from django import forms as djforms
        form.fields["reschedule_reason"] = djforms.CharField(widget=djforms.Textarea(attrs={"rows": 2, "class": "form-control"}),
                                                             label="Reason for rescheduling")
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        charges = d["charges"] if d["charges"] is not None else services.calculate_charges(b.facility, d["start"], d["end"])
        try:
            services.update_booking(b, request.user, start=d["start"], end=d["end"], guests=d["guests"],
                                    event_type=d["event_type"], charges=charges, contact_number=d["contact_number"] or b.contact_number,
                                    additional_requirements=d["additional_requirements"], override_reason=d.get("override_reason", ""),
                                    action="RESCHEDULED" if reschedule else "UPDATED", reason=d.get("reschedule_reason", ""),
                                    customer_name=d.get("customer_name") if not b.is_member_booking else None)
        except ValidationError as e:
            _form_errors(form, e)
        else:
            messages.success(request, "Booking rescheduled." if reschedule else "Booking updated.")
            return redirect("bookings:detail", pk=pk)
    return render(request, "bookings/form.html", {"form": form, "booking": b, "creating": False, "reschedule": reschedule})


@require_cap("view_bookings")
def booking_detail(request, pk):
    b = get_object_or_404(Booking.objects.select_related("facility", "facility__facility_type", "member", "handled_by", "decided_by", "overridden_by"), pk=pk)
    conflicts = []
    if b.status == Booking.PENDING:
        conflicts = services.check_rules(b.facility, b.start, b.end, b.guests, b.member, exclude_pk=b.pk, now=b.created_at,
                                         customer_type=b.customer_type)
    return render(request, "bookings/detail.html", {
        "b": b, "history": b.history.select_related("performed_by"), "payments": b.payments.select_related("method", "category"),
        "dues": b.dues.all(), "reason_form": ReasonForm(), "check": conflicts, "now": timezone.now()})


@require_cap("view_bookings")
def booking_confirmation(request, pk):
    b = get_object_or_404(Booking.objects.select_related("facility", "member"), pk=pk)
    return render(request, "bookings/confirmation.html", {"b": b, "payments": b.payments.filter(status__in=("COMPLETED", "PARTIALLY_REFUNDED", "REFUNDED"))})


def _action(request, pk, fn, success, needs_reason=False):
    b = get_object_or_404(Booking, pk=pk)
    reason = request.POST.get("reason", "").strip()
    try:
        if needs_reason and not reason:
            raise ValidationError("A reason is required.")
        fn(b, reason)
        messages.success(request, success)
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))
    return redirect("bookings:detail", pk=pk)


@require_cap("approve_bookings")
@require_POST
def booking_approve(request, pk):
    override = request.POST.get("override_reason", "").strip()
    return _action(request, pk, lambda b, r: services.approve_booking(b, request.user, r, override), "Booking approved and confirmed.")


@require_cap("approve_bookings")
@require_POST
def booking_reject(request, pk):
    return _action(request, pk, lambda b, r: services.reject_booking(b, request.user, r), "Booking rejected.", True)


@require_cap("manage_bookings")
@require_POST
def booking_cancel(request, pk):
    return _action(request, pk, lambda b, r: services.cancel_booking(b, request.user, r),
                   "Booking cancelled. Any advance received can be refunded from the payment record.", True)


@require_cap("manage_bookings")
@require_POST
def booking_complete(request, pk):
    return _action(request, pk, lambda b, r: services.complete_booking(b, request.user), "Booking marked completed.")


@require_cap("view_bookings")
def availability(request):
    """JSON: live availability & rule check for the booking form."""
    try:
        f = Facility.objects.get(pk=request.GET.get("facility"))
        d = date.fromisoformat(request.GET["date"])
        st = time.fromisoformat(request.GET["start"])
        et = time.fromisoformat(request.GET["end"])
        ed = date.fromisoformat(request.GET["end_date"]) if request.GET.get("end_date") else d
    except Exception:
        return JsonResponse({"ok": None})
    start, end = combine(d, st), combine(ed, et)
    exclude = request.GET.get("exclude") or None
    mid = (request.GET.get("member") or "").split(" - ")[0].strip()
    member = Member.objects.filter(member_id__iexact=mid).first() if mid else None
    guests = int(request.GET.get("guests") or 0)
    ctype = Booking.NON_MEMBER if request.GET.get("customer_type") == Booking.NON_MEMBER else Booking.MEMBER
    chk = services.check_rules(f, start, end, guests, member if ctype == Booking.MEMBER else None, exclude_pk=exclude,
                               customer_type=ctype)
    day_bookings = Booking.objects.filter(facility=f, status__in=Booking.ACTIVE_STATUSES,
                                          start__lt=combine(d, time.max), end__gt=combine(d, time.min)).order_by("start")
    return JsonResponse({
        "ok": chk.ok, "conflicts": chk.conflicts, "violations": chk.violations, "warnings": chk.warnings,
        "charges": str(services.calculate_charges(f, start, end)) if end > start else "0",
        "capacity": f.capacity, "advance_percent": f.advance_percent,
        "day": [{"ref": b.reference, "status": b.status, "from": timezone.localtime(b.start).strftime("%H:%M"),
                 "to": timezone.localtime(b.end).strftime("%d %b %H:%M")} for b in day_bookings],
    })


# ---------------------------------------------------------------- Calendar
STATUS_COLORS = {"CONFIRMED": "success", "PENDING": "warning", "CANCELLED": "secondary", "REJECTED": "dark", "COMPLETED": "primary"}


@require_cap("view_bookings")
def calendar_view(request):
    view = request.GET.get("view", "month")
    try:
        anchor = date.fromisoformat(request.GET.get("date", ""))
    except ValueError:
        anchor = timezone.localdate()
    facility_id = request.GET.get("facility") or ""
    statuses = request.GET.getlist("status") or ["CONFIRMED", "PENDING"]

    if view == "day":
        start_d, end_d = anchor, anchor
        prev_d, next_d = anchor - timedelta(days=1), anchor + timedelta(days=1)
        title = anchor.strftime("%A, %d %B %Y")
    elif view == "week":
        start_d = anchor - timedelta(days=anchor.weekday())
        end_d = start_d + timedelta(days=6)
        prev_d, next_d = start_d - timedelta(days=7), start_d + timedelta(days=7)
        title = f"{start_d:%d %b} - {end_d:%d %b %Y}"
    else:
        view = "month"
        first = anchor.replace(day=1)
        start_d = first - timedelta(days=first.weekday())
        last = first.replace(day=pycal.monthrange(first.year, first.month)[1])
        end_d = last + timedelta(days=6 - last.weekday())
        prev_d = (first - timedelta(days=1)).replace(day=1)
        next_d = last + timedelta(days=1)
        title = first.strftime("%B %Y")

    qs = Booking.objects.filter(status__in=statuses, start__lt=combine(end_d, time.max), end__gt=combine(start_d, time.min)) \
        .select_related("facility", "member").order_by("start")
    if facility_id:
        qs = qs.filter(facility_id=facility_id)
    bookings = list(qs)
    for b in bookings:
        b.color = STATUS_COLORS.get(b.status, "secondary")
        b.lstart, b.lend = timezone.localtime(b.start), timezone.localtime(b.end)

    days = []
    d = start_d
    today = timezone.localdate()
    while d <= end_d:
        items = [b for b in bookings if b.lstart.date() <= d <= b.lend.date()]
        days.append({"date": d, "items": items, "in_month": d.month == anchor.month, "is_today": d == today})
        d += timedelta(days=1)
    weeks = [days[i:i + 7] for i in range(0, len(days), 7)]

    facilities = Facility.objects.exclude(status=Facility.INACTIVE)
    day_rows = []
    if view == "day":
        for f in (facilities.filter(pk=facility_id) if facility_id else facilities):
            day_rows.append({"facility": f, "items": [b for b in bookings if b.facility_id == f.pk]})
    return render(request, "bookings/calendar.html", {
        "view": view, "anchor": anchor, "title": title, "weeks": weeks, "days": days, "prev": prev_d, "next": next_d,
        "today": today, "facilities": facilities, "facility_id": facility_id, "statuses": statuses,
        "all_statuses": Booking.STATUS_CHOICES, "day_rows": day_rows, "bookings": bookings,
        "today_bookings": Booking.objects.filter(status=Booking.CONFIRMED, start__date__lte=today, end__date__gte=today).select_related("facility", "member")[:10],
    })
