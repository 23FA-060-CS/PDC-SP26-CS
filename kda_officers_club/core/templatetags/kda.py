from decimal import Decimal

from django import template
from django.utils.html import format_html
from django.utils.http import urlencode

from core.utils import mask_cnic, mask_phone

register = template.Library()

BADGES = {
    # membership
    "ACTIVE": "success", "PENDING": "warning", "EXPIRED": "danger", "SUSPENDED": "secondary",
    "CANCELLED": "dark", "REJECTED": "dark", "EXPIRING": "warning",
    # finance
    "COMPLETED": "success", "REVERSED": "danger", "REFUNDED": "info", "PARTIALLY_REFUNDED": "info",
    "PAID": "success", "PARTIAL": "warning", "UNPAID": "danger", "WAIVED": "secondary",
    # bookings
    "CONFIRMED": "success",
    # facilities
    "AVAILABLE": "success", "MAINTENANCE": "warning", "INACTIVE": "secondary",
    # visitors
    "INSIDE": "success", "LEFT": "secondary",
    # imports
    "VALID": "success", "INVALID": "danger", "DUPLICATE": "warning", "IMPORTED": "primary",
    "SKIPPED": "secondary", "UPLOADED": "info", "VALIDATED": "info",
}


@register.filter
def badge(status, label=None):
    key = str(status or "").upper()
    color = BADGES.get(key, "secondary")
    text = label or key.replace("_", " ").title()
    return format_html('<span class="badge status-badge bg-{}-subtle text-{}-emphasis border border-{}-subtle">{}</span>',
                       color, color, color, text)


@register.filter
def cnic(value, user):
    if user and user.is_authenticated and user.has_perm("core.view_sensitive"):
        return value or ""
    return mask_cnic(value)


@register.filter
def phone(value, user):
    if user and user.is_authenticated and (user.has_perm("core.view_members")):
        return value or ""
    return mask_phone(value)


@register.filter
def money(value):
    try:
        v = Decimal(value or 0)
    except Exception:
        return value
    return f"{v:,.2f}"


@register.filter
def has_cap(caps, name):
    return name in (caps or set())


@register.simple_tag(takes_context=True)
def query_replace(context, **kwargs):
    q = context["request"].GET.copy()
    for k, v in kwargs.items():
        if v is None or v == "":
            q.pop(k, None)
        else:
            q[k] = v
    return "?" + q.urlencode()


@register.simple_tag(takes_context=True)
def sort_link(context, field, label):
    req = context["request"]
    current = req.GET.get("sort", "")
    q = req.GET.copy()
    if current == field:
        q["sort"] = f"-{field}"
        icon = "fa-sort-up"
    elif current == f"-{field}":
        q["sort"] = field
        icon = "fa-sort-down"
    else:
        q["sort"] = field
        icon = "fa-sort text-muted opacity-50"
    q.pop("page", None)
    return format_html('<a class="sort-link" href="?{}">{} <i class="fa-solid {}"></i></a>', q.urlencode(), label, icon)


@register.filter
def get_item(d, key):
    try:
        return d.get(key)
    except AttributeError:
        return None


@register.filter
def action_label(value):
    """Human readable audit action, e.g. REPORT_EXPORTED -> Report exported."""
    return str(value or "").replace("_", " ").strip().capitalize()
