from django.conf import settings
from django.db import models


class Notification(models.Model):
    INFO, WARNING, DANGER, SUCCESS = "info", "warning", "danger", "success"
    LEVELS = [(INFO, "Info"), (WARNING, "Warning"), (DANGER, "Critical"), (SUCCESS, "Success")]
    CATEGORIES = [("EXPIRY", "Membership expiry"), ("RENEWAL", "Upcoming renewal"), ("DUES", "Outstanding payment"),
                  ("APPLICATION", "Pending application"), ("BOOKING_APPROVAL", "Booking approval"),
                  ("BOOKING_REMINDER", "Booking reminder"), ("MAINTENANCE", "Facility maintenance"),
                  ("PAYMENT", "Payment"), ("ADMIN", "Administrative message"), ("SYSTEM", "System")]

    title = models.CharField(max_length=200)
    message = models.TextField(blank=True)
    level = models.CharField(max_length=10, choices=LEVELS, default=INFO)
    category = models.CharField(max_length=20, choices=CATEGORIES, default="SYSTEM", db_index=True)
    link = models.CharField(max_length=255, blank=True)
    # Audience: a specific user, or every user holding a capability, or everyone (both blank)
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name="notifications")
    audience_cap = models.CharField(max_length=60, blank=True)
    dedupe_key = models.CharField(max_length=150, unique=True, null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title


class NotificationRead(models.Model):
    notification = models.ForeignKey(Notification, on_delete=models.CASCADE, related_name="reads")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    read_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["notification", "user"], name="uniq_notification_read")]
