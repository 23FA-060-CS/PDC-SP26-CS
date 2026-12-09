from django import forms

from core.forms import StyledFormMixin
from core.models import ClubSettings
from core.validators import normalize_cnic, normalize_phone
from finance.forms import MemberLookupField


class VisitForm(StyledFormMixin, forms.Form):
    full_name = forms.CharField(max_length=150, label="Visitor name")
    phone = forms.CharField(max_length=20, label="Contact number")
    cnic = forms.CharField(max_length=15, required=False, label="CNIC")
    visiting_member = MemberLookupField(required=False, label="Visiting member (ID)")
    purpose = forms.CharField(max_length=200, label="Purpose of visit")
    vehicle_number = forms.CharField(max_length=30, required=False)
    remarks = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        if ClubSettings.load().visitor_cnic_required:
            self.fields["cnic"].required = True

    def clean_cnic(self):
        return normalize_cnic(self.cleaned_data.get("cnic"))

    def clean_phone(self):
        return normalize_phone(self.cleaned_data.get("phone"))


class CheckInForm(StyledFormMixin, forms.Form):
    member = MemberLookupField()
    guests_count = forms.IntegerField(min_value=0, initial=0, label="Accompanying guests")
    remarks = forms.CharField(max_length=255, required=False)
