from django.urls import path

from . import backup_views, views

app_name = "core"
urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("search/", views.global_search, name="search"),
    path("api/member-lookup/", views.member_lookup, name="member_lookup"),
    path("settings/", views.settings_hub, name="settings_hub"),
    path("settings/club/", views.settings_view, name="settings"),
    path("settings/backups/", backup_views.backup_list, name="backups"),
    path("settings/backups/create/", backup_views.backup_create, name="backup_create"),
    path("settings/backups/<int:pk>/verify/", backup_views.backup_verify, name="backup_verify"),
]
