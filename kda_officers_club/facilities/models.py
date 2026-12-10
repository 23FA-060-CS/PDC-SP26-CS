from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from core.validators import validate_image_file


class FacilityType(models.Model):
    name = models.CharField(max_length=80, unique=True)
    icon = models.CharField(max_length=40, default="fa-building", help_text="Font Awesome icon class")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Facility(models.Model):
    AVAILABLE, MAINTENANCE, INACTIVE = "AVAILABLE", "MAINTENANCE", "INACTIVE"
    STATUS_CHOICES = [(AVAILABLE, "Available"), (MAINTENANCE, "Under maintenance"), (INACTIVE, "Inactive")]
    PER_BOOKING, PER_HOUR, PER_DAY = "PER_BOOKING", "PER_HOUR", "PER_DAY"
    CHARGE_UNITS = [(PER_BOOKING, "Per booking / event"), (PER_HOUR, "Per hour"), (PER_DAY, "Per day / night")]

    name = models.CharField(max_length=120, unique=True)
    facility_type = models.ForeignKey(FacilityType, on_delete=models.PROTECT, related_name="facilities")
    description = models.TextField(blank=True)
    location = models.CharField(max_length=150, blank=True)
    capacity = models.PositiveIntegerField(default=0, help_text="Maximum guests (0 = not applicable)")
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=AVAILABLE, db_index=True)
    image = models.ImageField(upload_to="facilities/", blank=True, validators=[validate_image_file])

    charge_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"), validators=[MinValueValidator(0)])
    charge_unit = models.CharField(max_length=12, choices=CHARGE_UNITS, default=PER_BOOKING)
    advance_percent = models.PositiveSmallIntegerField(default=0, help_text="Suggested advance payment % (0 = none)")

    opening_time = models.TimeField(null=True, blank=True, help_text="Blank = open 24 hours")
    closing_time = models.TimeField(null=True, blank=True)
    setup_buffer_minutes = models.PositiveIntegerField(default=0, help_text="Gap required before each booking")
    cleanup_buffer_minutes = models.PositiveIntegerField(default=0, help_text="Gap required after each booking")
    min_duration_minutes = models.PositiveIntegerField(default=30)
    max_duration_hours = models.PositiveIntegerField(default=0, help_text="0 = no limit")
    min_advance_hours = models.PositiveIntegerField(default=0, help_text="Minimum notice before booking start")
    max_advance_days = models.PositiveIntegerField(default=365, help_text="How far ahead bookings may be made (0 = no limit)")
    requires_approval = models.BooleanField(default=True, help_text="Bookings start as Pending and need approval")
    members_only = models.BooleanField(
        default=True, verbose_name="Members only",
        help_text="Untick to also accept non-member (public) bookings, e.g. sports courts. "
                  "Non-member bookings need the customer's name and mobile number.")
    booking_rules = models.TextField(blank=True)
    maintenance_info = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["facility_type__name", "name"]
        verbose_name_plural = "facilities"

    def __str__(self):
        return self.name

    @property
    def allows_non_members(self):
        return not self.members_only

    @property
    def is_bookable(self):
        return self.status == self.AVAILABLE


class MaintenanceRecord(models.Model):
    SCHEDULED, IN_PROGRESS, DONE = "SCHEDULED", "IN_PROGRESS", "DONE"
    STATUS_CHOICES = [(SCHEDULED, "Scheduled"), (IN_PROGRESS, "In progress"), (DONE, "Completed")]

    facility = models.ForeignKey(Facility, on_delete=models.CASCADE, related_name="maintenance_records")
    title = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=SCHEDULED)
    blocks_bookings = models.BooleanField(default=True)
    cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-start_at"]

    def __str__(self):
        return f"{self.facility} - {self.title}"
