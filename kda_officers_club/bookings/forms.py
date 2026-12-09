from datetime import datetime, time
from decimal import Decimal

from django import forms
from django.utils import timezone

from core.forms import DateInput, StyledFormMixin, TimeInput
from core.validators import normalize_phone
from facilities.models import Facility, FacilityType
from finance.forms import MemberLookupField

from .models import Booking


def combine(d, t):
    return timezone.make_aware(datetime.combine(d, t), timezone.get_current_timezone())


class BookingForm(StyledFormMixin, forms.Form):
    facility = forms.ModelChoiceField(queryset=Facility.objects.exclude(status=Facility.INACTIVE).select_related("facility_type"))
    member = MemberLookupField()
    booking_date = forms.DateField(widget=DateInput, label="Booking date")
    start_time = forms.TimeField(widget=TimeInput)
    end_date = forms.DateField(widget=DateInput, required=False, label="End date",
                               help_text="For multi-day bookings (e.g. guest rooms). Blank = same day.")
    end_time = forms.TimeField(widget=TimeInput)
    guests = forms.IntegerField(min_value=0, initial=0, label="Number of guests")
    event_type = forms.CharField(max_length=100, required=False)
    contact_number = forms.CharField(max_length=20, required=False, help_text="Defaults to member's mobile")
    charges = forms.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0"), required=False,
                                 help_text="Leave blank to calculate from facility tariff.")
    additional_requirements = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}))
    override_reason = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}),
                                      label="Override reason (managers only)",
                                      help_text="Required only to override operating hours, notice, capacity or maintenance restrictions.")

    def __init__(self, *args, booking=None, user=None, **kwargs):
        self.booking = booking
        super().__init__(*args, **kwargs)
        if booking:
            self.fields["facility"].disabled = True
            self.fields["member"].disabled = True
            self.fields["member"].required = False
            self.fields["facility"].required = False
        if not (user and user.has_perm("core.override_booking_rules")):
            del self.fields["override_reason"]

    def clean_contact_number(self):
        return normalize_phone(self.cleaned_data.get("contact_number"))

    def clean(self):
        d = super().clean()
        if self.booking:
            d["facility"] = self.booking.facility
            d["member"] = self.booking.member
        bd, st, et = d.get("booking_date"), d.get("start_time"), d.get("end_time")
        if bd and st and et:
            ed = d.get("end_date") or bd
            d["start"] = combine(bd, st)
            d["end"] = combine(ed, et)
            if d["end"] <= d["start"]:
                self.add_error("end_time", "End must be after start. For overnight bookings set the end date.")
        return d


class BookingFilterForm(StyledFormMixin, forms.Form):
    q = forms.CharField(required=False, label="Search")
    date_from = forms.DateField(required=False, widget=DateInput)
    date_to = forms.DateField(required=False, widget=DateInput)
    facility = forms.ModelChoiceField(Facility.objects.all(), required=False, empty_label="All facilities")
    facility_type = forms.ModelChoiceField(FacilityType.objects.all(), required=False, empty_label="All types")
    status = forms.ChoiceField(required=False, choices=[("", "All statuses")] + Booking.STATUS_CHOICES)
