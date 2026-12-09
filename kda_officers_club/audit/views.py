from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from core.exports import export_response
from core.permissions import require_cap

from .models import AuditLog


@require_cap("view_audit")
def log_list(request):
    qs = AuditLog.objects.select_related("user")
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(username__icontains=q) | Q(object_repr__icontains=q) | Q(message__icontains=q) | Q(object_id=q))
    if request.GET.get("action"):
        qs = qs.filter(action=request.GET["action"])
    if request.GET.get("model"):
        qs = qs.filter(model_label=request.GET["model"])
    if request.GET.get("from"):
        qs = qs.filter(timestamp__date__gte=request.GET["from"])
    if request.GET.get("to"):
        qs = qs.filter(timestamp__date__lte=request.GET["to"])
    fmt = request.GET.get("export")
    if fmt:
        rows = ([a.timestamp, a.username, a.action, a.model_label, a.object_id, a.object_repr, a.message, a.ip_address,
                 str(a.changes)[:500]] for a in qs[:20000])
        resp = export_response(fmt, f"audit_{timezone.localdate()}", ["Timestamp", "User", "Action", "Model", "Object ID",
                                                                     "Object", "Message", "IP", "Changes"], rows, "Audit Log")
        if resp:
            return resp
    actions = AuditLog.objects.order_by("action").values_list("action", flat=True).distinct()
    models = AuditLog.objects.exclude(model_label="").order_by("model_label").values_list("model_label", flat=True).distinct()
    page = Paginator(qs, 40).get_page(request.GET.get("page"))
    return render(request, "audit/list.html", {"page": page, "actions": actions, "models": models, "q": q})


@require_cap("view_audit")
def log_detail(request, pk):
    return render(request, "audit/detail.html", {"a": get_object_or_404(AuditLog, pk=pk)})
