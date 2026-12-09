from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone

from core.forms import DateInput, StyledFormMixin
from core.validators import normalize_cnic, normalize_phone
from memberships.models import MembershipCategory, MembershipPlan

from .models import Dependent, Member, MemberDocument


class MemberForm(StyledFormMixin, forms.ModelForm):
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

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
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
            self.initial["cnic"] = "Hidden - restricted"

    def clean_cnic(self):
        if self.fields["cnic"].disabled:
            return self.instance.cnic
        cnic = normalize_cnic(self.cleaned_data.get("cnic"))
        if cnic and Member.objects.filter(cnic=cnic).exclude(pk=self.instance.pk).exists():
            raise ValidationError("A member with this CNIC already exists.")
        return cnic

    def clean_mobile(self):
        return normalize_phone(self.cleaned_data.get("mobile"))

    def clean_alt_mobile(self):
        return normalize_phone(self.cleaned_data.get("alt_mobile"))

    def clean_emergency_contact_phone(self):
        return normalize_phone(self.cleaned_data.get("emergency_contact_phone"))

    def clean_date_of_birth(self):
        dob = self.cleaned_data.get("date_of_birth")
        if dob and dob > timezone.localdate():
            raise ValidationError("Date of birth cannot be in the future.")
        return dob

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
