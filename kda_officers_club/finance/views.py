from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from audit import services as audit
from bookings.models import Booking
from core.exports import export_response
from core.forms import ReasonForm
from core.permissions import has_cap, require_cap
from members.models import Member

from . import services
from .forms import DueForm, PaymentCategoryForm, PaymentFilterForm, PaymentForm, PaymentMethodForm, RefundForm
from .models import Due, Payment, PaymentAdjustment, PaymentCategory, PaymentMethod
from .receipts import render_receipt_pdf

SORTS = {"payment_date", "-payment_date", "amount", "-amount", "transaction_id", "-transaction_id", "member_name", "-member_name"}


def filtered_payments(request):
    form = PaymentFilterForm(request.GET or None)
    qs = Payment.objects.select_related("member", "category", "method", "recorded_by", "booking")
    if form.is_valid():
        d = form.cleaned_data
        if d["q"]:
            q = d["q"].strip()
            qs = qs.filter(Q(transaction_id__icontains=q) | Q(receipt_number__icontains=q) | Q(member__member_id__icontains=q)
                           | Q(member_name__icontains=q) | Q(reference_number__icontains=q))
        if d["date_from"]:
            qs = qs.filter(payment_date__gte=d["date_from"])
        if d["date_to"]:
            qs = qs.filter(payment_date__lte=d["date_to"])
        if d["category"]:
            qs = qs.filter(category=d["category"])
        if d["method"]:
            qs = qs.filter(method=d["method"])
        if d["status"]:
            qs = qs.filter(status=d["status"])
    if request.GET.get("member"):
        qs = qs.filter(member_id=request.GET["member"])
    sort = request.GET.get("sort")
    return form, qs.order_by(sort if sort in SORTS else "-payment_date", "-id")


@require_cap("view_finance")
def payment_list(request):
    form, qs = filtered_payments(request)
    totals = qs.filter(status__in=Payment.COUNTED_STATUSES).aggregate(s=Sum("amount"))["s"] or 0
    fmt = request.GET.get("export")
    if fmt:
        headers = ["Transaction ID", "Receipt No", "Date", "Member ID", "Member", "Category", "Method", "Amount",
                   "Status", "Reference", "Recorded By"]
        rows = ([p.transaction_id, p.receipt_number or "", p.payment_date, p.payer_ref, p.member_name, p.category.name,
                 p.method.name, p.amount, p.get_status_display(), p.reference_number, p.recorded_by.display_name] for p in qs)
        audit.log("EXPORT", message=f"Payments exported ({fmt})", model_label="finance.Payment")
        resp = export_response(fmt, f"payments_{timezone.localdate()}", headers, rows, "Payment Transactions")
        if resp:
            return resp
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    pending = Payment.objects.filter(status=Payment.PENDING).count()
    return render(request, "finance/payment_list.html", {"form": form, "page": page, "totals": totals, "pending": pending})


def _pk_param(request, name):
    """Numeric id from the query string, or None (a malformed value must not cause a server error)."""
    v = request.GET.get(name, "")
    return int(v) if v.isdigit() else None


@require_cap("record_payment")
def payment_create(request):
    member_pk, due_pk, booking_pk = (_pk_param(request, n) for n in ("member", "due", "booking"))
    member = Member.objects.filter(pk=member_pk).first() if member_pk else None
    due = Due.objects.filter(pk=due_pk).select_related("member", "category").first() if due_pk else None
    booking = Booking.objects.filter(pk=booking_pk).select_related("member").first() if booking_pk else None
    if due:
        member = due.member
        if not due.member_id:          # charge of a non-member booking
            booking = booking or due.booking
    if booking:
        member = booking.member
        due = due or booking.dues.filter(is_waived=False).first()
    initial = {}
    if member:
        initial["member"] = f"{member.member_id} - {member.full_name}"
    if due:
        initial.update(due=due.pk, category=due.category_id, amount=due.balance)
    form = PaymentForm(request.POST or None, user=request.user, member=member, booking=booking, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            payment, created = services.record_payment(
                member=d.get("member"), amount=d["amount"], category=d["category"], method=d["method"], user=request.user,
                idempotency_key=d["idempotency_key"], due=d.get("due"), payment_date=d["payment_date"],
                reference_number=d["reference_number"], remarks=d["remarks"], finalize=d.get("finalize", False),
                booking=booking if (booking and not d.get("due")) else None)
        except ValidationError as e:
            form.add_error(None, e)
        else:
            if not created:
                messages.warning(request, "This payment was already submitted; showing the original record (duplicate prevented).")
            elif payment.status == Payment.COMPLETED:
                messages.success(request, f"Payment recorded and finalised. Receipt {payment.receipt_number} issued.")
            else:
                messages.success(request, "Payment recorded and awaiting finalisation by the Accounts Officer.")
            return redirect("finance:payment_detail", pk=payment.pk)
    return render(request, "finance/payment_form.html", {"form": form, "member": member, "booking": booking})


@require_cap("view_finance")
def payment_detail(request, pk):
    p = get_object_or_404(Payment.objects.select_related("member", "category", "method", "due", "booking", "recorded_by", "finalized_by"), pk=pk)
    return render(request, "finance/payment_detail.html", {
        "p": p, "adjustments": p.adjustments.select_related("performed_by", "method"),
        "reason_form": ReasonForm(), "refund_form": RefundForm(initial={"amount": p.amount - p.refunded_amount})})


@require_cap("finalize_payment")
@require_POST
def payment_finalize(request, pk):
    p = get_object_or_404(Payment, pk=pk)
    try:
        p = services.finalize_payment(p, request.user)
        messages.success(request, f"Payment finalised. Receipt {p.receipt_number} issued.")
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))
    return redirect("finance:payment_detail", pk=pk)


@require_cap("record_payment")
@require_POST
def payment_cancel(request, pk):
    p = get_object_or_404(Payment, pk=pk)
    if p.recorded_by_id != request.user.pk and not has_cap(request.user, "finalize_payment"):
        raise PermissionDenied
    try:
        services.cancel_pending_payment(p, request.user, request.POST.get("reason", "").strip())
        messages.success(request, "Pending payment cancelled.")
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))
    return redirect("finance:payment_detail", pk=pk)


@require_cap("reverse_payment")
@require_POST
def payment_reverse(request, pk):
    p = get_object_or_404(Payment, pk=pk)
    try:
        adj = services.reverse_payment(p, request.user, request.POST.get("reason", "").strip())
        messages.success(request, f"Payment reversed ({adj.reference}). The original record is preserved.")
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))
    return redirect("finance:payment_detail", pk=pk)


@require_cap("reverse_payment")
@require_POST
def payment_refund(request, pk):
    p = get_object_or_404(Payment, pk=pk)
    form = RefundForm(request.POST)
    if form.is_valid():
        try:
            adj = services.refund_payment(p, request.user, form.cleaned_data["amount"], form.cleaned_data["reason"],
                                          form.cleaned_data["method"])
            messages.success(request, f"Refund {adj.reference} recorded.")
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
    else:
        messages.error(request, "Enter a valid refund amount and reason.")
    return redirect("finance:payment_detail", pk=pk)


@require_cap("finalize_payment")
@require_POST
def payment_note(request, pk):
    p = get_object_or_404(Payment, pk=pk)
    reason = request.POST.get("reason", "").strip()
    if reason:
        services.add_correction_note(p, request.user, reason)
        messages.success(request, "Correction note added.")
    return redirect("finance:payment_detail", pk=pk)


@require_cap("view_finance")
def receipt(request, pk):
    p = get_object_or_404(Payment.objects.select_related("member", "category", "method", "due", "booking", "recorded_by", "finalized_by"), pk=pk)
    if not p.receipt_number:
        messages.error(request, "A receipt is issued only after the payment is finalised.")
        return redirect("finance:payment_detail", pk=pk)
    if request.GET.get("format") == "pdf":
        resp = HttpResponse(render_receipt_pdf(p), content_type="application/pdf")
        disp = "attachment" if request.GET.get("download") else "inline"
        resp["Content-Disposition"] = f'{disp}; filename="receipt_{p.receipt_number}.pdf"'
        audit.log("RECEIPT_PRINTED", obj=p)
        return resp
    from .receipts import amount_in_words
    return render(request, "finance/receipt.html", {"p": p, "words": amount_in_words(p.amount)})


# ---------------------------------------------------------------- Dues
@require_cap("view_finance")
def due_list(request):
    qs = services.outstanding_dues_queryset().select_related("member", "category", "booking")
    show = request.GET.get("show", "outstanding")
    if show == "all":
        qs = Due.objects.select_related("member", "category", "booking")
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(reference__icontains=q) | Q(member__member_id__icontains=q) | Q(member__full_name__icontains=q)
                       | Q(booking__customer_name__icontains=q) | Q(description__icontains=q))
    if request.GET.get("category"):
        qs = qs.filter(category_id=request.GET["category"])
    qs = qs.order_by("due_date")
    total = sum((d.balance for d in qs), 0) if show != "all" else None
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    return render(request, "finance/due_list.html", {"page": page, "show": show, "q": q, "total": total,
                                                     "categories": PaymentCategory.objects.all(), "reason_form": ReasonForm()})


@require_cap("record_payment")
def due_create(request):
    initial = {}
    if request.GET.get("member"):
        m = Member.objects.filter(pk=request.GET["member"]).first()
        if m:
            initial["member"] = f"{m.member_id} - {m.full_name}"
    form = DueForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        due = services.create_due(member=d["member"], category=d["category"], amount=d["amount"],
                                  description=d["description"], user=request.user, due_date=d["due_date"])
        messages.success(request, f"Due {due.reference} created.")
        return redirect("members:detail", pk=due.member_id)
    return render(request, "finance/due_form.html", {"form": form})


@require_cap("reverse_payment")
@require_POST
def due_waive(request, pk):
    due = get_object_or_404(Due, pk=pk)
    try:
        services.waive_due(due, request.user, request.POST.get("reason", "").strip())
        messages.success(request, f"Due {due.reference} waived.")
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))
    return redirect(request.POST.get("next") or "finance:due_list")


@require_cap("view_finance")
def adjustment_list(request):
    qs = PaymentAdjustment.objects.select_related("payment", "payment__member", "performed_by")
    if request.GET.get("type"):
        qs = qs.filter(adjustment_type=request.GET["type"])
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    return render(request, "finance/adjustment_list.html", {"page": page, "types": PaymentAdjustment.TYPE_CHOICES})


@require_cap("view_finance")
def member_dues_json(request):
    mid = (request.GET.get("member") or "").split(" - ")[0].strip()
    m = Member.objects.filter(member_id__iexact=mid).first()
    if not m:
        return JsonResponse({"dues": []})
    data = [{"id": d.pk, "label": f"{d.reference} - {d.description} (balance {d.balance:,.2f})", "balance": str(d.balance),
             "category": d.category_id} for d in m.dues.filter(is_waived=False).select_related("category") if d.balance > 0]
    return JsonResponse({"dues": data, "member": m.full_name, "status": m.effective_status_label})


# ---------------------------------------------------------------- Configuration
@require_cap("view_finance")
def config(request):
    return render(request, "finance/config.html", {"categories": PaymentCategory.objects.all(), "methods": PaymentMethod.objects.all()})


def _config_edit(request, model, form_cls, pk, title):
    obj = get_object_or_404(model, pk=pk) if pk else None
    before = audit.snapshot(obj) if obj else {}
    form = form_cls(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        audit.log("CONFIG_FINANCE_SAVED", obj=saved, changes=audit.diff(before, audit.snapshot(saved)))
        messages.success(request, f"{title} saved.")
        return redirect("finance:config")
    return render(request, "memberships/simple_form.html", {"form": form, "title": title, "obj": obj, "back": "finance:config"})


@require_cap("manage_finance_config")
def category_edit(request, pk=None):
    return _config_edit(request, PaymentCategory, PaymentCategoryForm, pk, "Payment Category")


@require_cap("manage_finance_config")
def method_edit(request, pk=None):
    return _config_edit(request, PaymentMethod, PaymentMethodForm, pk, "Payment Method")
