from django.urls import path

from . import views

app_name = "notifications"
urlpatterns = [
    path("", views.notification_list, name="list"),
    path("<int:pk>/open/", views.notification_open, name="open"),
    path("read-all/", views.mark_all_read, name="mark_all_read"),
    path("dropdown/", views.dropdown, name="dropdown"),
    path("announce/", views.announce, name="announce"),
    path("refresh/", views.refresh, name="refresh"),
]
