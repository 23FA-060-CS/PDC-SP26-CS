from datetime import datetime, time
from decimal import Decimal

from django import forms
from django.utils import timezone

from core.forms import DateInput, HighlightErrorsMixin, StyledFormMixin, TimeInput
from core.validators import MOBILE_EXAMPLE, clean_person_name, clean_pk_mobile, normalize_phone
from facilities.models import Facility, FacilityType
from finance.forms import MemberLookupField

from .models import Booking


def combine(d, t):
    return timezone.make_aware(datetime.combine(d, t), timezone.get_current_timezone())


class FacilitySelect(forms.Select):
    """Marks each option with whether the facility accepts non-member bookings (used to show/hide the choice)."""

    def create_option(self, name, value, *args, **kwargs):
        option = super().create_option(name, value, *args, **kwargs)
        instance = getattr(value, "instance", None)
        if instance is not None:
            option["attrs"]["data-public"] = "1" if instance.allows_non_members else "0"
        return option


class BookingForm(HighlightErrorsMixin, StyledFormMixin, forms.Form):
    facility = forms.ModelChoiceField(queryset=Facility.objects.exclude(status=Facility.INACTIVE).select_related("facility_type"),
                                      widget=FacilitySelect)
    customer_type = forms.ChoiceField(choices=Booking.CUSTOMER_TYPES, initial=Booking.MEMBER, label="Booking for",
                                      widget=forms.RadioSelect,
                                      help_text="Non-member bookings are accepted only by facilities that are not members-only.")
    member = MemberLookupField(required=False, help_text="Required for member bookings.")
    customer_name = forms.CharField(max_length=150, required=False, label="Customer name",
                                    widget=forms.TextInput(attrs={"placeholder": "e.g. Ahmed Raza", "autocomplete": "name",
                                                                  "data-validate": "name"}),
                                    help_text="Required for non-member bookings.")
    booking_date = forms.DateField(widget=DateInput, label="Booking date")
    start_time = forms.TimeField(widget=TimeInput)
    end_date = forms.DateField(widget=DateInput, required=False, label="End date",
                               help_text="For multi-day bookings (e.g. guest rooms). Blank = same day.")
    end_time = forms.TimeField(widget=TimeInput)
    guests = forms.IntegerField(min_value=0, initial=0, label="Number of guests")
    event_type = forms.CharField(max_length=100, required=False)
    contact_number = forms.CharField(max_length=20, required=False, label="Contact mobile",
                                     widget=forms.TextInput(attrs={"placeholder": MOBILE_EXAMPLE, "inputmode": "numeric",
                                                                   "autocomplete": "tel"}),
                                     help_text="Members: defaults to the member's mobile. Non-members: required, "
                                               f"11 digits starting with 03 (e.g. {MOBILE_EXAMPLE}).")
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
            self.fields["facility"].required = False
            self.fields["customer_type"].disabled = True     # who the booking is for never changes
            self.fields["customer_type"].required = False
            self.fields["member"].disabled = True
            if booking.is_member_booking:
                del self.fields["customer_name"]
            else:
                del self.fields["member"]
        self.fields["customer_type"].widget.attrs["class"] = "btn-check"
        if not (user and user.has_perm("core.override_booking_rules")):
            del self.fields["override_reason"]

    def _customer_type(self):
        if self.booking:
            return self.booking.customer_type
        return self.cleaned_data.get("customer_type") or self.data.get("customer_type") or Booking.MEMBER

    def clean_customer_name(self):
        value = self.cleaned_data.get("customer_name", "")
        if self._customer_type() == Booking.NON_MEMBER:
            return clean_person_name(value)          # required for non-members
        return ""

    def clean_contact_number(self):
        value = self.cleaned_data.get("contact_number")
        if self._customer_type() == Booking.NON_MEMBER:
            return clean_pk_mobile(value, required=True)
        return normalize_phone(value)

    def clean(self):
        d = super().clean()
        if self.booking:
            d["facility"] = self.booking.facility
            d["member"] = self.booking.member
            d["customer_type"] = self.booking.customer_type
        ctype, facility = d.get("customer_type"), d.get("facility")
        if ctype == Booking.MEMBER and not self.booking and not d.get("member") and "member" not in self.errors:
            self.add_error("member", "Select the member this booking is for.")
        if ctype == Booking.NON_MEMBER:
            d["member"] = None
            if facility is not None and facility.members_only and not self.booking:
                self.add_error("customer_type", f"{facility.name} accepts members only. Choose a member, "
                                                "or allow non-member bookings in the facility's settings.")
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
    customer_type = forms.ChoiceField(required=False, choices=[("", "Members & non-members")] + Booking.CUSTOMER_TYPES,
                                      label="Customer")
