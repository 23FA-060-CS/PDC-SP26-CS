import json
from datetime import date, timedelta

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone

from audit import services as audit
from core.exports import export_response
from core.permissions import has_cap, require_cap
from facilities.models import Facility
from finance.models import PaymentCategory
from memberships.models import MembershipCategory
from members.models import Member

from .registry import REPORTS


def _date(v, default):
    try:
        return date.fromisoformat(v)
    except (TypeError, ValueError):
        return default


def parse_filters(request):
    today = timezone.localdate()
    preset = request.GET.get("preset")
    d_from = _date(request.GET.get("from"), today.replace(day=1))
    d_to = _date(request.GET.get("to"), today)
    if preset == "today":
        d_from = d_to = today
    elif preset == "week":
        d_from, d_to = today - timedelta(days=today.weekday()), today - timedelta(days=today.weekday()) + timedelta(days=6)
    elif preset == "month":
        d_from = today.replace(day=1)
        d_to = (d_from + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    elif preset == "year":
        d_from, d_to = today.replace(month=1, day=1), today.replace(month=12, day=31)
    if d_to < d_from:
        d_from, d_to = d_to, d_from
    if (d_to - d_from).days > 3660:
        d_from = d_to - timedelta(days=3660)
    try:
        days = max(1, min(int(request.GET.get("days", 30)), 365))
    except ValueError:
        days = 30
    try:
        year = int(request.GET.get("year", today.year))
    except ValueError:
        year = today.year
    return {"date_from": d_from, "date_to": d_to, "days": days, "year": year, "preset": preset or "",
            "category": request.GET.get("category") or "", "category_pay": request.GET.get("category_pay") or "",
            "facility": request.GET.get("facility") or "", "status": request.GET.get("status") or "",
            "member": (request.GET.get("member") or "").split(" - ")[0].strip(), "q": request.GET.get("q", "").strip(),
            "_user": request.user}


def _display(v):
    from datetime import datetime as dt
    from decimal import Decimal
    if v is None:
        return ("", False)
    if isinstance(v, dt):
        return (timezone.localtime(v).strftime("%d %b %Y %H:%M") if timezone.is_aware(v) else v.strftime("%d %b %Y %H:%M"), False)
    if isinstance(v, date):
        return (v.strftime("%d %b %Y"), False)
    if isinstance(v, Decimal):
        return (f"{v:,.2f}", True)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return (f"{v:,}" if isinstance(v, int) else f"{v:,.2f}", True)
    return (str(v), False)


def _allowed(user, rep):
    return has_cap(user, *rep["caps"])


@require_cap("view_reports", "view_financial_reports", "view_visitors", any_of=True)
def index(request):
    sections = {}
    for rep in REPORTS.values():
        if _allowed(request.user, rep):
            sections.setdefault(rep["section"], []).append(rep)
    return render(request, "reports/index.html", {"sections": sections})


def run_report(request, slug):
    rep = REPORTS.get(slug)
    if not rep:
        raise Http404
    if not request.user.is_authenticated:
        from django.contrib.auth.views import redirect_to_login
        return redirect_to_login(request.get_full_path())
    if not _allowed(request.user, rep):
        raise PermissionDenied
    f = parse_filters(request)
    data = rep["fn"](f)
    rows = data["rows"]
    if f["q"]:
        ql = f["q"].lower()
        rows = [r for r in rows if any(ql in str(c).lower() for c in r)]
    subtitle = ""
    if "date" in rep["filters"]:
        subtitle = f"{f['date_from']:%d %b %Y} to {f['date_to']:%d %b %Y}"
    elif "year" in rep["filters"]:
        subtitle = str(f["year"])
    elif "days" in rep["filters"]:
        subtitle = f"Next {f['days']} days"
    fmt = request.GET.get("export")
    if fmt:
        audit.log("REPORT_EXPORTED", message=f"{rep['title']} ({fmt}) {subtitle}")
        resp = export_response(fmt, f"{slug}_{timezone.localdate()}", data["headers"], rows, rep["title"], subtitle, data.get("totals"))
        if resp:
            return resp
    display_rows = [[_display(c) for c in r] for r in rows]
    display_totals = [_display(c) for c in data["totals"]] if data.get("totals") else None
    ctx = {"rep": rep, "f": f, "headers": data["headers"], "rows": display_rows, "totals": display_totals, "summary": data.get("summary"),
           "subtitle": subtitle, "chart_json": json.dumps(data["chart"]) if data.get("chart") else "",
           "categories": MembershipCategory.objects.all(), "pay_categories": PaymentCategory.objects.all(),
           "facilities": Facility.objects.all(), "statuses": Member.STATUS_CHOICES,
           "years": range(timezone.localdate().year - 5, timezone.localdate().year + 2),
           "print_mode": request.GET.get("print") == "1"}
    return render(request, "reports/print.html" if ctx["print_mode"] else "reports/report.html", ctx)
