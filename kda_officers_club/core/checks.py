"""Startup checks (shown by runserver, migrate and `manage.py check`)."""
from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles import finders
from django.core.checks import Warning, register

from .branding import OFFICIAL_LOGO


@register()
def official_logo_present(app_configs, **kwargs):
    issues = []
    if not finders.find(OFFICIAL_LOGO):
        issues.append(Warning(
            f"The official logo static/{OFFICIAL_LOGO} is missing, so pages fall back to no logo.",
            hint="Update the project files (git pull) so the logo file is present.", id="kda.W001"))
    root = Path(settings.STATIC_ROOT)
    if not settings.DEBUG and root.is_dir() and any(root.iterdir()) and not (root / OFFICIAL_LOGO).exists():
        issues.append(Warning(
            f"Collected static files in {root} do not include {OFFICIAL_LOGO}; the web server cannot show the logo.",
            hint="Run: python manage.py collectstatic --noinput", id="kda.W002"))
    return issues
