from django.conf import settings
from django.db import models
from django.utils import timezone


class Visitor(models.Model):
    full_name = models.CharField(max_length=150, db_index=True)
    phone = models.CharField(max_length=20, db_index=True)
    cnic = models.CharField("CNIC", max_length=15, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["full_name"]

    def __str__(self):
        return self.full_name


class Visit(models.Model):
    visitor = models.ForeignKey(Visitor, on_delete=models.PROTECT, related_name="visits")
    visiting_member = models.ForeignKey("members.Member", null=True, blank=True, on_delete=models.PROTECT, related_name="visitor_logs")
    purpose = models.CharField(max_length=200)
    pass_number = models.CharField(max_length=30, unique=True)
    entry_at = models.DateTimeField(default=timezone.now, db_index=True)
    exit_at = models.DateTimeField(null=True, blank=True)
    vehicle_number = models.CharField(max_length=30, blank=True)
    remarks = models.TextField(blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    exit_recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-entry_at"]

    def __str__(self):
        return self.pass_number

    @property
    def status(self):
        return "LEFT" if self.exit_at else "INSIDE"
