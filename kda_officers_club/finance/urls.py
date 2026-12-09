from django.urls import path

from . import views

app_name = "finance"
urlpatterns = [
    path("", views.payment_list, name="payment_list"),
    path("new/", views.payment_create, name="payment_create"),
    path("<int:pk>/", views.payment_detail, name="payment_detail"),
    path("<int:pk>/finalize/", views.payment_finalize, name="payment_finalize"),
    path("<int:pk>/cancel/", views.payment_cancel, name="payment_cancel"),
    path("<int:pk>/reverse/", views.payment_reverse, name="payment_reverse"),
    path("<int:pk>/refund/", views.payment_refund, name="payment_refund"),
    path("<int:pk>/note/", views.payment_note, name="payment_note"),
    path("<int:pk>/receipt/", views.receipt, name="receipt"),
    path("dues/", views.due_list, name="due_list"),
    path("dues/new/", views.due_create, name="due_create"),
    path("dues/<int:pk>/waive/", views.due_waive, name="due_waive"),
    path("adjustments/", views.adjustment_list, name="adjustment_list"),
    path("api/member-dues/", views.member_dues_json, name="member_dues_json"),
    path("config/", views.config, name="config"),
    path("config/categories/new/", views.category_edit, name="category_create"),
    path("config/categories/<int:pk>/", views.category_edit, name="category_edit"),
    path("config/methods/new/", views.method_edit, name="method_create"),
    path("config/methods/<int:pk>/", views.method_edit, name="method_edit"),
]
