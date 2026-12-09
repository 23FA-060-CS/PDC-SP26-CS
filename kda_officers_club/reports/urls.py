from django.urls import path

from . import views

app_name = "reports"
urlpatterns = [
    path("", views.index, name="index"),
    path("outstanding-dues/", views.run_report, {"slug": "outstanding-dues"}, name="outstanding_dues"),
    path("<slug:slug>/", views.run_report, name="run"),
]
