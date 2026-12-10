from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from audit import services as audit
from audit.models import AuditLog
from core.exports import export_response
from core.forms import ReasonForm
from core.permissions import has_cap, require_cap
from core.validators import normalize_cnic
from finance.services import member_outstanding
from memberships import services as msvc

from .forms import DependentForm, DocumentForm, MemberForm, MemberSearchForm
from .models import Dependent, Member, MemberDocument

SORTS = {"member_id", "-member_id", "full_name", "-full_name", "membership_expiry", "-membership_expiry",
         "registration_date", "-registration_date", "status", "-status", "category__name", "-category__name"}


def filtered_members(request):
    form = MemberSearchForm(request.GET or None)
    qs = Member.objects.select_related("category", "plan")
    archived = False
    if form.is_valid():
        d = form.cleaned_data
        archived = d.get("archived")
        q = (d.get("q") or "").strip()
        if q:
            cond = Q(member_id__icontains=q) | Q(full_name__icontains=q) | Q(mobile__icontains=q) | Q(alt_mobile__icontains=q)
            digits = "".join(c for c in q if c.isdigit())
            if len(digits) == 13:
                cond |= Q(cnic=normalize_cnic(digits))
            elif len(digits) >= 5 and has_cap(request.user, "view_sensitive"):
                cond |= Q(cnic__icontains=q)
            qs = qs.filter(cond)
        if d.get("category"):
            qs = qs.filter(category=d["category"])
        if d.get("status"):
            qs = qs.with_effective_status(d["status"])
        if d.get("expiry_from"):
            qs = qs.filter(membership_expiry__gte=d["expiry_from"])
        if d.get("expiry_to"):
            qs = qs.filter(membership_expiry__lte=d["expiry_to"])
    qs = qs.filter(is_archived=bool(archived))
    sort = request.GET.get("sort")
    qs = qs.order_by(sort if sort in SORTS else "member_id")
    return form, qs


@require_cap("view_members")
def member_list(request):
    form, qs = filtered_members(request)
    fmt = request.GET.get("export")
    if fmt:
        rows = ([m.member_id, m.full_name, m.father_name, m.cnic if has_cap(request.user, "view_sensitive") else "", m.mobile,
                 m.email, m.category.name, m.plan.name if m.plan else "", m.registration_date, m.membership_start,
                 m.membership_expiry, m.effective_status_label, m.organization, m.designation] for m in qs)
        headers = ["Member ID", "Full Name", "Father Name", "CNIC", "Mobile", "Email", "Category", "Plan",
                   "Registered", "Start", "Expiry", "Status", "Organization", "Designation"]
        audit.log("EXPORT", message=f"Member list exported ({fmt})", model_label="members.Member")
        resp = export_response(fmt, f"members_{timezone.localdate()}", headers, rows, "Member Registry")
        if resp:
            return resp
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    return render(request, "members/list.html", {"form": form, "page": page, "total": qs.count()})


@require_cap("manage_members")
def member_create(request):
    form = MemberForm(request.POST or None, request.FILES or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        member = form.save(commit=False)
        d = form.cleaned_data
        if d.get("custom_member_id"):
            member.member_id = d["custom_member_id"]
            member.legacy_member_id = True
        try:
            msvc.register_member(member, request.user, activate=d.get("activate_now", False),
                                 start_date=d.get("start_date"), charge_fees=d.get("charge_fees", True))
        except ValidationError as e:
            form.add_error(None, e)
        except IntegrityError as e:
            # Another device saved the same CNIC between validation and save
            if not _duplicate_cnic(e):
                raise
            member.pk = None
            form.add_error("cnic", "A member with this CNIC was just registered from another device.")
        else:
            messages.success(request, f"Member {member.member_id} - {member.full_name} registered successfully.")
            return redirect("members:detail", pk=member.pk)
    return render(request, "members/form.html", {"form": form, "creating": True})


def _duplicate_cnic(error):
    return "uniq_member_cnic_nonblank" in str(error)


@require_cap("manage_members")
def member_edit(request, pk):
    member = get_object_or_404(Member, pk=pk)
    if member.is_archived:
        messages.warning(request, "Archived members must be restored before editing.")
        return redirect("members:detail", pk=pk)
    tracked = [f for f in MemberForm.Meta.fields if f not in ("photo",)]
    before = audit.snapshot(member, tracked + ["photo"])
    form = MemberForm(request.POST or None, request.FILES or None, instance=member, user=request.user)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                m = form.save()
                changes = audit.diff(before, audit.snapshot(m, tracked + ["photo"]))
                if "cnic" in changes and not has_cap(request.user, "view_sensitive"):
                    changes["cnic"] = "changed"
                audit.log("MEMBER_UPDATED", obj=m, changes=changes)
        except IntegrityError as e:
            if not _duplicate_cnic(e):
                raise
            form.add_error("cnic", "A member with this CNIC was just registered from another device.")
        else:
            messages.success(request, "Member record updated.")
            return redirect("members:detail", pk=pk)
    return render(request, "members/form.html", {"form": form, "member": member, "creating": False})


@require_cap("view_members")
def member_detail(request, pk):
    member = get_object_or_404(Member.objects.select_related("category", "plan", "created_by"), pk=pk)
    ctx = {"member": member, "tab": request.GET.get("tab", "overview"),
           "records": member.membership_records.select_related("plan", "performed_by")[:50],
           "dependents": member.dependents.all(), "documents": member.documents.select_related("uploaded_by"),
           "bookings": member.bookings.select_related("facility")[:50],
           "cards": member.cards.all()[:10], "checkins": member.checkins.all()[:10],
           "reason_form": ReasonForm(), "dependent_form": DependentForm(), "document_form": DocumentForm()}
    if has_cap(request.user, "view_finance"):
        ctx["payments"] = member.payments.select_related("category", "method", "recorded_by")[:100]
        ctx["dues"] = member.dues.select_related("category").order_by("-due_date")
        ctx["outstanding"] = member_outstanding(member)
    ctx["activity"] = AuditLog.objects.filter(model_label="members.Member", object_id=str(member.pk))[:30]
    from memberships.forms import RenewForm
    ctx["renew_form"] = RenewForm(member=member)
    return render(request, "members/detail.html", ctx)


@require_cap("view_members")
def member_print(request, pk):
    member = get_object_or_404(Member, pk=pk)
    ctx = {"member": member, "records": member.membership_records.all()[:20], "dependents": member.dependents.all()}
    if has_cap(request.user, "view_finance"):
        ctx["payments"] = member.payments.all()[:30]
        ctx["outstanding"] = member_outstanding(member)
    audit.log("MEMBER_PROFILE_PRINTED", obj=member)
    return render(request, "members/print.html", ctx)


@require_cap("archive_members")
@require_POST
def member_archive(request, pk):
    member = get_object_or_404(Member, pk=pk)
    form = ReasonForm(request.POST)
    if not form.is_valid():
        messages.error(request, "A reason is required to archive a member.")
    elif member.is_archived:
        messages.info(request, "Member is already archived.")
    else:
        member.is_archived = True
        member.archived_at = timezone.now()
        member.archived_by = request.user
        member.archive_reason = form.cleaned_data["reason"]
        member.save(update_fields=["is_archived", "archived_at", "archived_by", "archive_reason", "updated_at"])
        audit.log("MEMBER_ARCHIVED", obj=member, message=member.archive_reason)
        messages.success(request, "Member archived. The record and history are preserved and can be restored.")
    return redirect("members:detail", pk=pk)


@require_cap("archive_members")
@require_POST
def member_restore(request, pk):
    member = get_object_or_404(Member, pk=pk)
    if member.is_archived:
        member.is_archived = False
        member.save(update_fields=["is_archived", "updated_at"])
        audit.log("MEMBER_RESTORED", obj=member)
        messages.success(request, "Member restored.")
    return redirect("members:detail", pk=pk)


# ---------------------------------------------------------------- Dependents
@require_cap("manage_members")
def dependent_edit(request, pk, dep_pk=None):
    member = get_object_or_404(Member, pk=pk)
    dep = get_object_or_404(Dependent, pk=dep_pk, member=member) if dep_pk else None
    form = DependentForm(request.POST or None, instance=dep)
    if request.method == "POST" and form.is_valid():
        d = form.save(commit=False)
        d.member = member
        d.save()
        audit.log("DEPENDENT_SAVED", obj=member, changes={"dependent": d.full_name, "relationship": d.relationship})
        messages.success(request, "Dependent saved.")
        return redirect(f"/members/{pk}/?tab=family")
    return render(request, "members/dependent_form.html", {"form": form, "member": member, "dependent": dep})


@require_cap("manage_members")
@require_POST
def dependent_delete(request, pk, dep_pk):
    dep = get_object_or_404(Dependent, pk=dep_pk, member_id=pk)
    audit.log("DEPENDENT_REMOVED", obj=dep.member, changes={"dependent": dep.full_name, "relationship": dep.relationship})
    dep.delete()
    messages.success(request, "Dependent removed.")
    return redirect(f"/members/{pk}/?tab=family")


# ---------------------------------------------------------------- Documents
@require_cap("manage_members")
@require_POST
def document_upload(request, pk):
    member = get_object_or_404(Member, pk=pk)
    form = DocumentForm(request.POST, request.FILES)
    if form.is_valid():
        doc = form.save(commit=False)
        doc.member = member
        doc.uploaded_by = request.user
        doc.original_name = request.FILES["file"].name[:255]
        doc.save()
        audit.log("DOCUMENT_UPLOADED", obj=member, changes={"document": doc.title, "file": doc.original_name})
        messages.success(request, "Document uploaded.")
    else:
        messages.error(request, "Upload failed: " + "; ".join(e for errs in form.errors.values() for e in errs))
    return redirect(f"/members/{pk}/?tab=documents")


@require_cap("manage_members")
@require_POST
def document_delete(request, pk, doc_pk):
    doc = get_object_or_404(MemberDocument, pk=doc_pk, member_id=pk)
    audit.log("DOCUMENT_DELETED", obj=doc.member, changes={"document": doc.title, "file": doc.original_name})
    doc.file.delete(save=False)
    doc.delete()
    messages.success(request, "Document deleted.")
    return redirect(f"/members/{pk}/?tab=documents")


@require_cap("view_members")
def member_photo(request, pk):
    from core.media import serve_protected
    member = get_object_or_404(Member, pk=pk)
    if not member.photo:
        raise Http404
    return serve_protected(request, member.photo)


@require_cap("view_members")
def document_download(request, pk, doc_pk):
    from core.media import serve_protected
    doc = get_object_or_404(MemberDocument, pk=doc_pk, member_id=pk)
    if not has_cap(request.user, "manage_members", "view_sensitive", any_of=True):
        raise PermissionDenied
    audit.log("DOCUMENT_VIEWED", obj=doc.member, changes={"document": doc.title})
    return serve_protected(request, doc.file, download_name=doc.original_name or None)
