from django import forms

from core.forms import DateTimeInput, StyledFormMixin, TimeInput

from .models import Facility, FacilityType, MaintenanceRecord


class FacilityForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Facility
        fields = ["name", "facility_type", "description", "location", "capacity", "status", "image",
                  "charge_amount", "charge_unit", "advance_percent", "opening_time", "closing_time",
                  "setup_buffer_minutes", "cleanup_buffer_minutes", "min_duration_minutes", "max_duration_hours",
                  "min_advance_hours", "max_advance_days", "requires_approval", "members_only", "booking_rules",
                  "maintenance_info"]
        widgets = {"opening_time": TimeInput, "closing_time": TimeInput}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["facility_type"].queryset = FacilityType.objects.filter(is_active=True)

    def clean(self):
        d = super().clean()
        o, c = d.get("opening_time"), d.get("closing_time")
        if bool(o) != bool(c):
            self.add_error("closing_time", "Set both opening and closing times, or leave both blank for 24-hour availability.")
        elif o and c and c <= o:
            self.add_error("closing_time", "Closing time must be after opening time.")
        if d.get("advance_percent") and d["advance_percent"] > 100:
            self.add_error("advance_percent", "Must be between 0 and 100.")
        return d


class FacilityTypeForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = FacilityType
        fields = ["name", "icon", "is_active"]


class MaintenanceForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = MaintenanceRecord
        fields = ["title", "description", "start_at", "end_at", "status", "blocks_bookings", "cost"]
        widgets = {"start_at": DateTimeInput, "end_at": DateTimeInput}

    def clean(self):
        d = super().clean()
        if d.get("start_at") and d.get("end_at") and d["end_at"] <= d["start_at"]:
            self.add_error("end_at", "End must be after start.")
        return d
