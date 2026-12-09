from django import forms

from core.forms import DateInput, StyledFormMixin

from .models import MembershipCategory, MembershipPlan


class CategoryForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = MembershipCategory
        fields = ["name", "code", "description", "is_active"]

    def clean_code(self):
        return self.cleaned_data["code"].strip().upper()


class PlanForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = MembershipPlan
        fields = ["name", "category", "plan_type", "duration_months", "registration_fee", "membership_fee",
                  "renewal_fee", "benefits", "eligibility", "description", "validity_conditions", "is_active"]

    def clean(self):
        d = super().clean()
        if d.get("plan_type") == MembershipPlan.CUSTOM and not d.get("duration_months"):
            self.add_error("duration_months", "Duration (months) is required for custom plans.")
        return d


class RenewForm(StyledFormMixin, forms.Form):
    plan = forms.ModelChoiceField(queryset=MembershipPlan.objects.none())
    start_date = forms.DateField(required=False, widget=DateInput,
                                 help_text="Leave blank: continues from current expiry (or today if already expired).")
    charge_fee = forms.BooleanField(required=False, initial=True, label="Create renewal fee due")
    reason = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}), label="Remarks")

    def __init__(self, *args, member=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["plan"].queryset = MembershipPlan.objects.filter(is_active=True).select_related("category")
        if member and member.plan_id:
            self.fields["plan"].initial = member.plan_id


class ApproveForm(StyledFormMixin, forms.Form):
    start_date = forms.DateField(required=False, widget=DateInput, help_text="Defaults to today.")
    charge_fees = forms.BooleanField(required=False, initial=True, label="Create registration / membership fee dues")
    reason = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}), label="Remarks")
