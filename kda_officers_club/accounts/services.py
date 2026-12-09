from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from .models import LoginHistory


def is_locked_out(username, ip):
    since = timezone.now() - timedelta(minutes=settings.LOGIN_LOCKOUT_MINUTES)
    recent = LoginHistory.objects.filter(timestamp__gte=since, success=False, event="LOGIN")
    by_user = recent.filter(username_attempted__iexact=username).count() if username else 0
    by_ip = recent.filter(ip_address=ip).count() if ip else 0
    return by_user >= settings.LOGIN_MAX_FAILED_ATTEMPTS or by_ip >= settings.LOGIN_MAX_FAILED_ATTEMPTS * 3


def record_login(request, username, user=None, success=False, event="LOGIN"):
    return LoginHistory.objects.create(
        user=user, username_attempted=(username or "")[:150], success=success, event=event,
        ip_address=getattr(request, "client_ip", None) or request.META.get("REMOTE_ADDR") or None,
        user_agent=request.META.get("HTTP_USER_AGENT", "")[:255],
    )
