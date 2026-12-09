from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from audit import services as audit
from core.forms import StyledFormMixin
from core.permissions import require_cap

from .models import Notification
from .services import mark_read, notify, refresh_system_notifications, visible_for


class AnnouncementForm(StyledFormMixin, forms.Form):
    title = forms.CharField(max_length=200)
    message = forms.CharField(widget=forms.Textarea(attrs={"rows": 3}), required=False)
    level = forms.ChoiceField(choices=Notification.LEVELS)


@login_required
def notification_list(request):
    qs = visible_for(request.user)
    f = request.GET.get("filter")
    if f == "unread":
        qs = qs.filter(is_read=False)
    if request.GET.get("category"):
        qs = qs.filter(category=request.GET["category"])
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    return render(request, "notifications/list.html", {"page": page, "categories": Notification.CATEGORIES,
                                                       "form": AnnouncementForm()})


@login_required
def notification_open(request, pk):
    n = get_object_or_404(visible_for(request.user), pk=pk)
    mark_read(request.user, [n])
    return redirect(n.link or "notifications:list")


@login_required
@require_POST
def mark_all_read(request):
    mark_read(request.user, visible_for(request.user).filter(is_read=False))
    messages.success(request, "All notifications marked as read.")
    return redirect("notifications:list")


@login_required
def dropdown(request):
    items = visible_for(request.user).filter(is_read=False)[:8]
    return JsonResponse({"count": visible_for(request.user).filter(is_read=False).count(),
                         "items": [{"id": n.pk, "title": n.title, "level": n.level, "when": n.created_at.isoformat()} for n in items]})


@require_cap("send_announcements")
@require_POST
def announce(request):
    form = AnnouncementForm(request.POST)
    if form.is_valid():
        n = notify(form.cleaned_data["title"], form.cleaned_data["message"], level=form.cleaned_data["level"],
                   category="ADMIN", created_by=request.user)
        audit.log("ANNOUNCEMENT_POSTED", obj=n)
        messages.success(request, "Announcement posted to all staff.")
    return redirect("notifications:list")


@login_required
@require_POST
def refresh(request):
    n = refresh_system_notifications(force=True)
    messages.success(request, f"Alerts refreshed ({n} new).")
    return redirect("notifications:list")
