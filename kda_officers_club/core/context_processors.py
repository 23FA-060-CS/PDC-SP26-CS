from .branding import LOGO_ALT, logo_url
from .models import ClubSettings
from .version import APP_VERSION


def club(request):
    cfg = ClubSettings.load()
    ctx = {"club": cfg, "brand_logo_url": logo_url(cfg), "brand_logo_alt": LOGO_ALT, "app_version": APP_VERSION}
    user = getattr(request, "user", None)
    if user and user.is_authenticated:
        from notifications.services import unread_count_for
        ctx["unread_notifications"] = unread_count_for(user)
        perms = {p.split(".", 1)[1] for p in user.get_all_permissions() if p.startswith("core.")}
        if user.is_superuser:
            from django.contrib.auth.models import Permission
            perms = set(Permission.objects.filter(content_type__app_label="core").values_list("codename", flat=True))
        ctx["caps"] = perms
        ctx["user_role"] = user.role_name
    return ctx
