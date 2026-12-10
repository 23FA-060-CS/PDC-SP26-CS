import uuid
from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone

from core.forms import DateInput, StyledFormMixin
from members.models import Member

from .models import Due, Payment, PaymentCategory, PaymentMethod


class MemberLookupField(forms.CharField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label", "Member ID")
        kwargs.setdefault("widget", forms.TextInput(attrs={"list": "member-options", "autocomplete": "off",
                                                           "placeholder": "Type Member ID or name",
                                                           "data-member-lookup": "1"}))
        super().__init__(*args, **kwargs)

    def clean(self, value):
        value = super().clean(value)
        if not value:
            return None
        mid = value.split(" - ")[0].strip()
        try:
            return Member.objects.get(member_id__iexact=mid, is_archived=False)
        except Member.DoesNotExist:
            raise ValidationError("No active (non-archived) member found with this Member ID.")


class PaymentForm(StyledFormMixin, forms.Form):
    member = MemberLookupField()
    due = forms.ModelChoiceField(queryset=Due.objects.none(), required=False, label="Against due / invoice",
                                 help_text="Optional. Select the outstanding due this payment settles.")
    category = forms.ModelChoiceField(queryset=PaymentCategory.objects.filter(is_active=True))
    method = forms.ModelChoiceField(queryset=PaymentMethod.objects.filter(is_active=True), label="Payment method")
    amount = forms.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"))
    payment_date = forms.DateField(widget=DateInput, initial=timezone.localdate)
    reference_number = forms.CharField(required=False, max_length=80, label="Reference / cheque no.")
    remarks = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))
    finalize = forms.BooleanField(required=False, initial=True, label="Finalise now and issue receipt")
    idempotency_key = forms.CharField(widget=forms.HiddenInput)

    def __init__(self, *args, user=None, member=None, booking=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["idempotency_key"].initial = uuid.uuid4().hex
        if not (user and user.has_perm("core.finalize_payment")):
            del self.fields["finalize"]
        self.non_member_booking = booking if (booking is not None and not booking.member_id) else None
        if self.non_member_booking:
            # Payer is the booking's non-member customer; there is no Member ID to enter.
            del self.fields["member"]
            self.fields["due"].queryset = booking.dues.filter(is_waived=False).select_related("category")
            self.fields["due"].label_from_instance = lambda d: f"{d.reference} - {d.description} (balance {d.balance:,.2f})"
            return
        mem = member
        if self.data.get("member"):
            mid = self.data.get("member").split(" - ")[0].strip()
            mem = Member.objects.filter(member_id__iexact=mid).first() or mem
        if mem:
            self.fields["due"].queryset = Due.objects.filter(member=mem, is_waived=False).select_related("category")
            self.fields["due"].label_from_instance = lambda d: f"{d.reference} - {d.description} (balance {d.balance:,.2f})"

    def clean_payment_date(self):
        d = self.cleaned_data["payment_date"]
        if d > timezone.localdate():
            raise ValidationError("Payment date cannot be in the future.")
        return d

    def clean(self):
        d = super().clean()
        if self.non_member_booking:
            d["member"] = None
        due, cat = d.get("due"), d.get("category")
        if due and cat and due.category_id != cat.id:
            d["category"] = due.category  # keep category consistent with the due
        return d


class DueForm(StyledFormMixin, forms.Form):
    member = MemberLookupField()
    category = forms.ModelChoiceField(queryset=PaymentCategory.objects.filter(is_active=True))
    description = forms.CharField(max_length=255)
    amount = forms.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"))
    due_date = forms.DateField(widget=DateInput, initial=timezone.localdate)


class RefundForm(StyledFormMixin, forms.Form):
    amount = forms.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"))
    method = forms.ModelChoiceField(queryset=PaymentMethod.objects.filter(is_active=True), required=False)
    reason = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}))


class PaymentCategoryForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = PaymentCategory
        fields = ["name", "code", "allow_partial", "is_active"]

    def clean_code(self):
        return self.cleaned_data["code"].strip().upper()

    def clean_is_active(self):
        if self.instance.pk and self.instance.is_system and not self.cleaned_data["is_active"]:
            raise ValidationError("System categories are used by automated workflows and cannot be deactivated.")
        return self.cleaned_data["is_active"]


class PaymentMethodForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = PaymentMethod
        fields = ["name", "requires_reference", "is_active"]


class PaymentFilterForm(StyledFormMixin, forms.Form):
    q = forms.CharField(required=False, label="Search")
    date_from = forms.DateField(required=False, widget=DateInput)
    date_to = forms.DateField(required=False, widget=DateInput)
    category = forms.ModelChoiceField(PaymentCategory.objects.all(), required=False, empty_label="All types")
    method = forms.ModelChoiceField(PaymentMethod.objects.all(), required=False, empty_label="All methods")
    status = forms.ChoiceField(required=False, choices=[("", "All statuses")] + Payment.STATUS_CHOICES)
