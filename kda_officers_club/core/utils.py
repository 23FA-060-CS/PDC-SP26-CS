import ipaddress
import uuid

from django.conf import settings


def _in_networks(ip, networks):
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for net in networks:
        try:
            if addr in ipaddress.ip_network(net, strict=False):
                return True
        except ValueError:
            continue
    return False


def client_ip(request):
    """Real client address. X-Real-IP / X-Forwarded-For are honoured only when the
    direct peer is a trusted reverse proxy (entries may be IPs or CIDR ranges)."""
    remote = request.META.get("REMOTE_ADDR", "")
    if _in_networks(remote, settings.TRUSTED_PROXIES):
        real = request.META.get("HTTP_X_REAL_IP") or request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0]
        real = (real or "").strip()
        if real:
            return real
    return remote


def ip_allowed(ip):
    nets = settings.ALLOWED_CLIENT_NETWORKS
    if not nets:
        return True
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if addr.is_loopback:
        return True
    for net in nets:
        try:
            if addr in ipaddress.ip_network(net, strict=False):
                return True
        except ValueError:
            continue
    return False


def mask_cnic(value):
    if not value:
        return ""
    return f"{value[:2]}***-*******-{value[-1]}" if len(value) >= 13 else "*****"


def mask_phone(value):
    if not value or len(value) < 4:
        return value or ""
    return "*" * (len(value) - 4) + value[-4:]


def new_token():
    return uuid.uuid4().hex


def safe_next(request, fallback):
    from django.utils.http import url_has_allowed_host_and_scheme
    nxt = request.POST.get("next") or request.GET.get("next")
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        return nxt
    return fallback
