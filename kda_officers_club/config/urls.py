from django.conf import settings
from django.templatetags.static import static
from django.urls import include, path
from django.views.generic import RedirectView
from django.views.static import serve

from members.card_views import verify_card

urlpatterns = [
    path("", include("core.urls")),
    path("accounts/", include("accounts.urls")),
    path("members/", include("members.urls")),
    path("memberships/", include("memberships.urls")),
    path("payments/", include("finance.urls")),
    path("bookings/", include("bookings.urls")),
    path("facilities/", include("facilities.urls")),
    path("visitors/", include("visitors.urls")),
    path("reports/", include("reports.urls")),
    path("notifications/", include("notifications.urls")),
    path("audit/", include("audit.urls")),
    path("imports/", include("imports.urls")),
    path("verify/<str:token>/", verify_card, name="verify_card"),
    # Browsers request /favicon.ico directly; point them at the central logo asset.
    path("favicon.ico", RedirectView.as_view(url=static("img/branding/kda-logo.png"), permanent=False)),
]

handler403 = "core.views.handler403"
handler404 = "core.views.handler404"
handler500 = "core.views.handler500"

if settings.DEBUG:
    from django.http import Http404

    def public_media(request, path):
        # Protected files (member photos/documents, imports) are only served by permission-checked views.
        if path.startswith("protected/"):
            raise Http404
        return serve(request, path, document_root=settings.MEDIA_ROOT)

    urlpatterns += [path("media/<path:path>", public_media)]
