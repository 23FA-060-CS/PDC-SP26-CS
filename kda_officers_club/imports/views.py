import os

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from audit import services as audit
from core.forms import StyledFormMixin
from core.permissions import has_cap, require_cap

from . import services
from .models import ImportBatch, ImportRow


class UploadForm(StyledFormMixin, forms.Form):
    file = forms.FileField(help_text="Excel (.xlsx) or CSV, maximum 5000 rows / 10 MB.")

    def clean_file(self):
        f = self.cleaned_data["file"]
        if os.path.splitext(f.name)[1].lower() not in (".xlsx", ".csv"):
            raise ValidationError("Only .xlsx or .csv files are accepted.")
        if f.size > 10 * 1024 * 1024:
            raise ValidationError("File too large (max 10 MB).")
        return f


@require_cap("import_members")
def batch_list(request):
    return render(request, "imports/list.html", {"batches": ImportBatch.objects.select_related("uploaded_by", "approved_by"),
                                                 "form": UploadForm()})


@require_cap("import_members")
def template_download(request):
    resp = HttpResponse(services.template_workbook(),
                        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = 'attachment; filename="member_import_template.xlsx"'
    return resp


@require_cap("import_members")
@require_POST
def upload(request):
    form = UploadForm(request.POST, request.FILES)
    if not form.is_valid():
        messages.error(request, " ".join(e for errs in form.errors.values() for e in errs))
        return redirect("imports:list")
    f = form.cleaned_data["file"]
    try:
        headers, data = services.read_file(f, f.name)
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))
        return redirect("imports:list")
    except Exception:
        messages.error(request, "The file could not be read. Make sure it is a valid .xlsx or UTF-8 .csv file.")
        return redirect("imports:list")
    f.seek(0)
    batch = ImportBatch.objects.create(file=f, original_name=f.name[:255], headers=headers, total_rows=len(data),
                                       column_mapping=services.auto_map(headers), uploaded_by=request.user)
    audit.log("IMPORT_UPLOADED", obj=batch, changes={"rows": len(data)})
    return redirect("imports:mapping", pk=batch.pk)


@require_cap("import_members")
def mapping(request, pk):
    batch = get_object_or_404(ImportBatch, pk=pk)
    if batch.status in (batch.IMPORTED, batch.CANCELLED):
        return redirect("imports:detail", pk=pk)
    if request.method == "POST":
        m = {}
        for field in services.FIELDS:
            col = request.POST.get(f"map_{field}", "")
            if col and col in batch.headers:
                m[field] = col
        missing = [services.FIELDS[k][0] for k, v in services.FIELDS.items() if v[1] and k not in m]
        if missing:
            messages.error(request, "Map the required fields: " + ", ".join(missing))
        else:
            batch.column_mapping = m
            batch.save(update_fields=["column_mapping"])
            services.validate_batch(batch)
            messages.success(request, "File validated. Review the preview before approving.")
            return redirect("imports:detail", pk=pk)
    fields = [(k, v[0], v[1], batch.column_mapping.get(k, "")) for k, v in services.FIELDS.items()]
    return render(request, "imports/mapping.html", {"batch": batch, "fields": fields})


@require_cap("import_members")
def detail(request, pk):
    batch = get_object_or_404(ImportBatch, pk=pk)
    rows = batch.rows.all()
    if request.GET.get("status"):
        rows = rows.filter(status=request.GET["status"])
    page = Paginator(rows, 50).get_page(request.GET.get("page"))
    return render(request, "imports/detail.html", {"batch": batch, "page": page, "can_approve": has_cap(request.user, "approve_imports"),
                                                   "statuses": ImportRow.STATUS_CHOICES})


@require_cap("import_members")
@require_POST
def toggle_row(request, pk, row_pk):
    row = get_object_or_404(ImportRow, pk=row_pk, batch_id=pk, status=ImportRow.VALID)
    if row.batch.status == ImportBatch.VALIDATED:
        row.include = not row.include
        row.save(update_fields=["include"])
    return redirect(request.POST.get("next") or f"/imports/{pk}/")


@require_cap("approve_imports")
@require_POST
def approve(request, pk):
    batch = get_object_or_404(ImportBatch, pk=pk)
    try:
        batch = services.approve_batch(batch, request.user)
        messages.success(request, f"{batch.imported_rows} member(s) imported.")
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))
    return redirect("imports:detail", pk=pk)


@require_cap("import_members")
@require_POST
def cancel(request, pk):
    batch = get_object_or_404(ImportBatch, pk=pk)
    if batch.status != batch.IMPORTED:
        batch.status = batch.CANCELLED
        batch.save(update_fields=["status"])
        audit.log("IMPORT_CANCELLED", obj=batch)
        messages.success(request, "Import cancelled.")
    return redirect("imports:list")


@require_cap("import_members")
def error_report(request, pk):
    from core.exports import export_xlsx
    batch = get_object_or_404(ImportBatch, pk=pk)
    rows = [[r.row_number, r.get_status_display(), "; ".join(r.errors)] + [r.raw.get(h, "") for h in batch.headers]
            for r in batch.rows.exclude(status__in=[ImportRow.VALID, ImportRow.IMPORTED])]
    return export_xlsx(f"import_{batch.pk}_issues", ["Row", "Status", "Problems"] + batch.headers, rows, title="Import issues")
