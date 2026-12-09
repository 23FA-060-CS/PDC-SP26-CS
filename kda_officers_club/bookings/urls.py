from django.urls import path

from . import views

app_name = "bookings"
urlpatterns = [
    path("", views.booking_list, name="list"),
    path("new/", views.booking_create, name="create"),
    path("calendar/", views.calendar_view, name="calendar"),
    path("availability/", views.availability, name="availability"),
    path("<int:pk>/", views.booking_detail, name="detail"),
    path("<int:pk>/edit/", views.booking_edit, name="edit"),
    path("<int:pk>/reschedule/", views.booking_edit, {"reschedule": True}, name="reschedule"),
    path("<int:pk>/confirmation/", views.booking_confirmation, name="confirmation"),
    path("<int:pk>/approve/", views.booking_approve, name="approve"),
    path("<int:pk>/reject/", views.booking_reject, name="reject"),
    path("<int:pk>/cancel/", views.booking_cancel, name="cancel"),
    path("<int:pk>/complete/", views.booking_complete, name="complete"),
]
