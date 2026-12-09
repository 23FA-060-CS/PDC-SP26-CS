from functools import wraps

from django.contrib.auth.mixins import AccessMixin
from django.core.exceptions import PermissionDenied


def cap(codename):
    return codename if "." in codename else f"core.{codename}"


def has_cap(user, *codenames, any_of=False):
    if not user.is_authenticated or not user.is_active:
        return False
    checks = [user.has_perm(cap(c)) for c in codenames]
    return any(checks) if any_of else all(checks)


def require_cap(*codenames, any_of=False):
    """View decorator: login required + server-side capability check."""

    def deco(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                from django.contrib.auth.views import redirect_to_login
                return redirect_to_login(request.get_full_path())
            if not has_cap(request.user, *codenames, any_of=any_of):
                raise PermissionDenied
            return view(request, *args, **kwargs)
        return wrapper
    return deco


class CapRequiredMixin(AccessMixin):
    required_caps = ()
    any_of = False

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not has_cap(request.user, *self.required_caps, any_of=self.any_of):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)


# Default role -> capability matrix (seeded by `setup_roles`; editable in Staff Management)
ROLE_MATRIX = {
    "Club Manager": [
        "view_members", "manage_members", "archive_members", "view_sensitive", "manage_memberships",
        "approve_applications", "manage_membership_config", "issue_cards", "view_finance",
        "record_payment", "finalize_payment", "reverse_payment", "manage_finance_config",
        "view_bookings", "manage_bookings", "approve_bookings", "override_booking_rules",
        "manage_facilities", "view_visitors", "manage_visitors", "view_reports",
        "view_financial_reports", "view_audit", "import_members", "approve_imports",
        "send_announcements",
    ],
    "Membership Officer": [
        "view_members", "manage_members", "view_sensitive", "manage_memberships", "issue_cards",
        "view_finance", "record_payment", "view_bookings", "view_reports", "import_members",
    ],
    "Accounts Officer": [
        "view_members", "view_finance", "record_payment", "finalize_payment", "reverse_payment",
        "view_bookings", "view_reports", "view_financial_reports",
    ],
    "Booking Officer": [
        "view_members", "view_bookings", "manage_bookings", "approve_bookings", "view_finance",
        "record_payment", "view_reports",
    ],
    "Reception Staff": [
        "view_members", "view_bookings", "view_visitors", "manage_visitors",
    ],
}
