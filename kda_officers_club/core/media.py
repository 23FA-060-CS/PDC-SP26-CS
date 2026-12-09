import mimetypes
import os

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse


def serve_protected(request, fieldfile, download_name=None):
    """Serve files only after the view's permission check. In production Nginx
    streams the file via X-Accel-Redirect from an `internal` location."""
    path = fieldfile.path
    if not os.path.abspath(path).startswith(os.path.abspath(settings.MEDIA_ROOT)) or not os.path.exists(path):
        raise Http404
    ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
    if settings.USE_X_ACCEL_REDIRECT:
        resp = HttpResponse(content_type=ctype)
        resp["X-Accel-Redirect"] = "/protected-media/" + fieldfile.name
    else:
        resp = FileResponse(open(path, "rb"), content_type=ctype)
    disp = "attachment" if download_name else "inline"
    name = download_name or os.path.basename(path)
    resp["Content-Disposition"] = f'{disp}; filename="{name}"'
    resp["Cache-Control"] = "private, no-store"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp
