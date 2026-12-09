from django.urls import path

from . import views

app_name = "memberships"
urlpatterns = [
    path("", views.overview, name="overview"),
    path("expiry/", views.expiry_tracking, name="expiry"),
    path("expiry/mark-expired/", views.bulk_mark_expired, name="bulk_mark_expired"),
    path("history/", views.history, name="history"),
    path("applications/", views.applications, name="applications"),
    path("applications/<int:pk>/approve/", views.approve, name="approve"),
    path("applications/<int:pk>/reject/", views.reject, name="reject"),
    path("member/<int:pk>/renew/", views.renew, name="renew"),
    path("member/<int:pk>/<str:action>/", views.lifecycle_action, name="action"),
    path("categories/", views.category_list, name="category_list"),
    path("categories/new/", views.category_edit, name="category_create"),
    path("categories/<int:pk>/", views.category_edit, name="category_edit"),
    path("plans/", views.plan_list, name="plan_list"),
    path("plans/new/", views.plan_edit, name="plan_create"),
    path("plans/<int:pk>/", views.plan_edit, name="plan_edit"),
]
