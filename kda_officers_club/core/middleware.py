import threading

from django.http import HttpResponseForbidden
from django.shortcuts import redirect
from django.urls import reverse

from .utils import client_ip, ip_allowed

_local = threading.local()


def get_current_request():
    return getattr(_local, "request", None)


class AllowedNetworkMiddleware:
    """Rejects requests from devices outside the configured office networks."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        ip = client_ip(request)
        request.client_ip = ip
        if not ip_allowed(ip):
            return HttpResponseForbidden(
                "<h1>Access denied</h1><p>This device is not authorised to access the club system.</p>")
        return self.get_response(request)


class RequestContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        _local.request = request
        try:
            return self.get_response(request)
        finally:
            _local.request = None


class ForcePasswordChangeMiddleware:
    ALLOWED = ("accounts:password_change", "accounts:logout")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user and user.is_authenticated and getattr(user, "must_change_password", False):
            allowed = {reverse(name) for name in self.ALLOWED}
            if request.path not in allowed and not request.path.startswith("/static/"):
                return redirect("accounts:password_change")
        return self.get_response(request)
