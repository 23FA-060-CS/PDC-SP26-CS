from django import forms
from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
from django.core.validators import MaxLengthValidator
from django.utils import timezone

from core.forms import DateInput, HighlightErrorsMixin, StyledFormMixin
from core.models import ClubSettings
from core.validators import (CNIC_EXAMPLE, MOBILE_EXAMPLE, clean_cnic_strict, clean_person_name, clean_pk_mobile,
                             normalize_cnic, normalize_phone)
from memberships.models import MembershipCategory, MembershipPlan

from .models import Dependent, Member, MemberDocument


# No HTML maxlength on these inputs: a browser silently cuts off extra characters, so a 12-digit number or a
# 14-digit CNIC would be shortened into a *different, valid-looking* value and saved without any error.
# Over-long input must reach validation and be rejected with a clear message instead.
MOBILE_ATTRS = {"placeholder": MOBILE_EXAMPLE, "inputmode": "numeric", "autocomplete": "tel", "data-validate": "mobile"}
STRICT_LENGTH_FIELDS = ("cnic", "mobile", "alt_mobile", "emergency_contact_phone")


class MemberForm(HighlightErrorsMixin, StyledFormMixin, forms.ModelForm):
    activate_now = forms.BooleanField(required=False, initial=False,
                                      label="Approve and activate membership immediately")
    start_date = forms.DateField(required=False, widget=DateInput, label="Membership start date")
    charge_fees = forms.BooleanField(required=False, initial=True, label="Create registration / membership fee dues")
    custom_member_id = forms.CharField(required=False, max_length=30, label="Existing official Member ID",
                                       help_text="Only when migrating an existing member number. Leave blank to auto-generate.")

    class Meta:
        model = Member
        fields = [
            "full_name", "father_name", "photo", "cnic", "date_of_birth", "gender", "mobile", "alt_mobile", "email",
            "address", "designation", "department", "organization", "service_number", "rank_grade",
            "retirement_status", "sponsoring_officer", "category", "plan", "registration_date",
            "emergency_contact_name", "emergency_contact_phone", "emergency_contact_relation",
            "family_information", "notes",
        ]
        widgets = {"date_of_birth": DateInput, "registration_date": DateInput,
                   "photo": forms.ClearableFileInput(attrs={"accept": "image/*"})}
        help_texts = {
            "full_name": "Letters, spaces, hyphens and apostrophes only (e.g. Muhammad Ali Khan, D'Souza).",
            "cnic": f"13 digits; dashes are added automatically (e.g. {CNIC_EXAMPLE}).",
            "mobile": f"11 digits starting with 03, no spaces or dashes (e.g. {MOBILE_EXAMPLE}).",
            "alt_mobile": "Optional. Same format as mobile.",
            "emergency_contact_phone": "Optional. Same format as mobile.",
            "email": "Optional (e.g. name@example.com).",
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        today = timezone.localdate()
        self.allow_future_registration = ClubSettings.load().allow_future_registration_date
        attrs = {
            "full_name": {"placeholder": "e.g. Muhammad Ali Khan", "data-validate": "name", "autocomplete": "name"},
            "cnic": {"placeholder": CNIC_EXAMPLE, "inputmode": "numeric", "data-validate": "cnic",
                     "autocomplete": "off"},
            "mobile": MOBILE_ATTRS, "alt_mobile": MOBILE_ATTRS, "emergency_contact_phone": MOBILE_ATTRS,
            "email": {"placeholder": "name@example.com", "data-validate": "email", "autocomplete": "email"},
            "date_of_birth": {"max": today.isoformat(), "data-validate": "date-not-future"},
        }
        if not self.allow_future_registration:
            attrs["registration_date"] = {"max": today.isoformat(), "data-validate": "date-not-future"}
        for name, extra in attrs.items():
            if name in self.fields:
                self.fields[name].widget.attrs.update(extra)
        for name in STRICT_LENGTH_FIELDS:
            # Drop the generic max-length limit (taken from the database column) so the browser never truncates,
            # and the field's own clean_<name>() reports the exact length problem.
            field = self.fields[name]
            field.widget.attrs.pop("maxlength", None)
            field.max_length = None
            field.validators = [v for v in field.validators if not isinstance(v, MaxLengthValidator)]
        if self.allow_future_registration:
            self.fields["registration_date"].help_text = "Future dates are allowed by an authorised exception in Settings."
        self.fields["category"].queryset = MembershipCategory.objects.filter(is_active=True)
        self.fields["plan"].queryset = MembershipPlan.objects.filter(is_active=True).select_related("category")
        self.fields["plan"].required = False
        creating = not self.instance.pk
        if not creating:
            for f in ("activate_now", "start_date", "charge_fees", "custom_member_id"):
                del self.fields[f]
            # Membership plan & category changes go through renewal workflow to keep history
            self.fields["category"].disabled = True
            self.fields["plan"].disabled = True
        else:
            if not (user and user.has_perm("core.approve_applications")):
                for f in ("activate_now", "start_date"):
                    del self.fields[f]
            if not (user and user.has_perm("core.import_members")):
                del self.fields["custom_member_id"]
        if user and not user.has_perm("core.view_sensitive") and not creating:
            self.fields["cnic"].disabled = True
            self.fields["cnic"].widget = forms.TextInput(attrs={"class": "form-control"})
            self.fields["cnic"].help_text = "Hidden: your role cannot view or change CNIC numbers."
            self.fields["cnic"].validators = []      # the placeholder below is never saved (see clean_cnic)
            self.initial["cnic"] = "Hidden - restricted"

    def _post_clean(self):
        super()._post_clean()
        # Show the database uniqueness check (uniq_member_cnic_nonblank) beside the CNIC field
        if NON_FIELD_ERRORS in self._errors:
            dup = [e for e in self.errors.as_data()[NON_FIELD_ERRORS] if e.code == "duplicate_cnic"]
            if dup:
                rest = [e for e in self.errors.as_data()[NON_FIELD_ERRORS] if e.code != "duplicate_cnic"]
                del self._errors[NON_FIELD_ERRORS]
                for e in rest:
                    self.add_error(None, e)
                if "cnic" not in self._errors:
                    self.add_error("cnic", ValidationError("A member with this CNIC is already registered.",
                                                           code="duplicate_cnic"))

    def clean_full_name(self):
        return clean_person_name(self.cleaned_data.get("full_name"))

    def clean_cnic(self):
        if self.fields["cnic"].disabled:
            return self.instance.cnic
        cnic = clean_cnic_strict(self.cleaned_data.get("cnic"))
        if cnic and Member.objects.filter(cnic=cnic).exclude(pk=self.instance.pk).exists():
            raise ValidationError("A member with this CNIC is already registered.", code="duplicate_cnic")
        return cnic

    def clean_mobile(self):
        return clean_pk_mobile(self.cleaned_data.get("mobile"), required=True)

    def clean_alt_mobile(self):
        return clean_pk_mobile(self.cleaned_data.get("alt_mobile"))

    def clean_emergency_contact_phone(self):
        return clean_pk_mobile(self.cleaned_data.get("emergency_contact_phone"))

    def clean_email(self):
        return (self.cleaned_data.get("email") or "").strip()

    def clean_date_of_birth(self):
        dob = self.cleaned_data.get("date_of_birth")
        if dob and dob > timezone.localdate():
            raise ValidationError("Date of birth cannot be in the future.")
        return dob

    def clean_registration_date(self):
        reg = self.cleaned_data.get("registration_date")
        if reg and reg > timezone.localdate() and not self.allow_future_registration:
            unchanged = self.instance.pk and reg == self.instance.registration_date
            if not unchanged:
                raise ValidationError("Registration date cannot be in the future. An administrator can allow this "
                                      "exception in Settings.")
        return reg

    def clean_custom_member_id(self):
        mid = (self.cleaned_data.get("custom_member_id") or "").strip().upper()
        if mid and Member.objects.filter(member_id__iexact=mid).exists():
            raise ValidationError("This Member ID is already in use.")
        return mid

    def clean(self):
        data = super().clean()
        plan, cat = data.get("plan"), data.get("category")
        if plan and cat and plan.category_id != cat.id:
            self.add_error("plan", "Selected plan does not belong to the selected category.")
        if data.get("activate_now") and not plan:
            self.add_error("plan", "A plan is required to activate the membership.")
        return data


class DependentForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Dependent
        fields = ["full_name", "relationship", "date_of_birth", "gender", "cnic", "phone", "is_card_holder", "notes"]
        widgets = {"date_of_birth": DateInput}

    def clean_cnic(self):
        return normalize_cnic(self.cleaned_data.get("cnic"))

    def clean_phone(self):
        return normalize_phone(self.cleaned_data.get("phone"))


class DocumentForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = MemberDocument
        fields = ["title", "doc_type", "file"]


class MemberSearchForm(StyledFormMixin, forms.Form):
    q = forms.CharField(required=False, label="Search")
    category = forms.ModelChoiceField(MembershipCategory.objects.all(), required=False, empty_label="All categories")
    status = forms.ChoiceField(required=False, choices=[("", "All statuses")] + Member.STATUS_CHOICES)
    expiry_from = forms.DateField(required=False, widget=DateInput)
    expiry_to = forms.DateField(required=False, widget=DateInput)
    archived = forms.BooleanField(required=False, label="Show archived")
