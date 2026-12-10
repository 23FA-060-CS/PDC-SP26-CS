"""Single source of truth for the club's visual identity (logo / favicon).

The official KDA logo ships as a static file. If an administrator uploads a
logo in Settings, that upload takes precedence everywhere, so future branding
changes need no code changes. The image is always used as-is: callers must
scale it proportionally and never recolour or crop it.
"""
from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles import finders
from django.templatetags.static import static

OFFICIAL_LOGO = "img/branding/kda-logo.png"
LOGO_ALT = "KDA Officers Club logo"


def _uploaded(club):
    try:
        if club is not None and club.logo and Path(club.logo.path).exists():
            return club.logo
    except (ValueError, NotImplementedError):
        pass
    return None


def logo_url(club=None):
    """URL for <img> tags and the favicon."""
    up = _uploaded(club)
    return up.url if up else static(OFFICIAL_LOGO)


def logo_path(club=None):
    """Filesystem path for PDF generation (ReportLab), or None if unavailable."""
    up = _uploaded(club)
    if up:
        return up.path
    found = finders.find(OFFICIAL_LOGO)
    if found:
        return found
    collected = Path(settings.STATIC_ROOT) / OFFICIAL_LOGO
    return str(collected) if collected.exists() else None


def draw_logo(canvas, x, y, size, pad=None, radius=None):
    """Draw the logo on a ReportLab canvas inside a white rounded tile of `size`
    (so it stays legible on the navy header bands). Proportions are preserved.
    Returns True if drawn."""
    from reportlab.lib import colors
    from reportlab.lib.utils import ImageReader

    path = logo_path(_club())
    if not path:
        return False
    try:
        img = ImageReader(path)
    except Exception:
        return False
    pad = size * 0.08 if pad is None else pad
    radius = size * 0.16 if radius is None else radius
    canvas.saveState()
    canvas.setFillColor(colors.white)
    canvas.setStrokeColor(colors.HexColor("#C9A54C"))
    canvas.setLineWidth(max(size * 0.012, 0.4))
    canvas.roundRect(x, y, size, size, radius, fill=1, stroke=1)
    canvas.drawImage(img, x + pad, y + pad, size - 2 * pad, size - 2 * pad, preserveAspectRatio=True,
                     anchor="c", mask="auto")
    canvas.restoreState()
    return True


def _club():
    from core.models import ClubSettings
    return ClubSettings.load()
