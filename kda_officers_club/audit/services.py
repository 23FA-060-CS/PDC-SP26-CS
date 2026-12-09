import datetime
import decimal

from django.db import models

from core.middleware import get_current_request

from .models import AuditLog


def _json_safe(v):
    if isinstance(v, (datetime.date, datetime.datetime, datetime.time)):
        return v.isoformat()
    if isinstance(v, decimal.Decimal):
        return str(v)
    if isinstance(v, models.Model):
        return str(v)
    from django.db.models.fields.files import FieldFile
    if isinstance(v, FieldFile):
        return v.name or ""
    if isinstance(v, (list, tuple, set)):
        return [_json_safe(x) for x in v]
    if isinstance(v, dict):
        return {str(k): _json_safe(x) for k, x in v.items()}
    return v


def snapshot(instance, fields=None):
    data = {}
    for f in instance._meta.concrete_fields:
        if fields and f.name not in fields:
            continue
        data[f.name] = _json_safe(getattr(instance, f.attname if f.is_relation else f.name))
    return data


def diff(before, after):
    out = {}
    for k in set(before) | set(after):
        if before.get(k) != after.get(k):
            out[k] = {"from": before.get(k), "to": after.get(k)}
    return out


def log(action, obj=None, changes=None, message="", user=None, request=None, model_label=None, object_id=None):
    request = request or get_current_request()
    if user is None and request is not None and getattr(request, "user", None) and request.user.is_authenticated:
        user = request.user
    entry = AuditLog(
        user=user if (user and getattr(user, "pk", None)) else None,
        username=getattr(user, "username", "") or "",
        action=action,
        changes=_json_safe(changes or {}),
        message=message[:2000],
    )
    if obj is not None:
        entry.model_label = obj._meta.label
        entry.object_id = str(obj.pk)
        entry.object_repr = str(obj)[:255]
    if model_label:
        entry.model_label = model_label
    if object_id is not None:
        entry.object_id = str(object_id)
    if request is not None:
        entry.ip_address = getattr(request, "client_ip", None) or request.META.get("REMOTE_ADDR") or None
        entry.user_agent = request.META.get("HTTP_USER_AGENT", "")[:255]
    entry.save()
    return entry
