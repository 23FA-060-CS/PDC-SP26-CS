from django.urls import path

from . import views

app_name = "visitors"
urlpatterns = [
    path("", views.visit_list, name="list"),
    path("new/", views.visit_create, name="create"),
    path("<int:pk>/", views.visit_detail, name="detail"),
    path("<int:pk>/exit/", views.visit_exit, name="exit"),
    path("<int:pk>/pass/", views.visit_pass, name="pass"),
    path("person/<int:visitor_pk>/", views.visitor_history, name="history"),
    path("check-in/", views.checkin, name="checkin"),
    path("check-in/<int:pk>/out/", views.checkout, name="checkout"),
    path("purge/", views.purge_old, name="purge"),
]
