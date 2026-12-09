from django import forms
from django.contrib.auth.models import Group, Permission
from django.contrib.auth.password_validation import validate_password

from core.forms import StyledFormMixin

from .models import User


class LoginForm(StyledFormMixin, forms.Form):
    username = forms.CharField(max_length=150, widget=forms.TextInput(attrs={"autofocus": True, "autocomplete": "username"}))
    password = forms.CharField(widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))


def capability_choices():
    return [(p.codename, p.name) for p in Permission.objects.filter(content_type__app_label="core").order_by("id")]


class StaffForm(StyledFormMixin, forms.ModelForm):
    role = forms.ModelChoiceField(queryset=Group.objects.order_by("name"), required=False,
                                  help_text="Role determines default permissions.")
    is_super_admin = forms.BooleanField(required=False, label="Super Administrator (full access)")
    extra_permissions = forms.MultipleChoiceField(required=False, widget=forms.CheckboxSelectMultiple,
                                                  help_text="Additional permissions beyond the role.")
    password1 = forms.CharField(label="Initial password", required=False, widget=forms.PasswordInput)
    password2 = forms.CharField(label="Confirm password", required=False, widget=forms.PasswordInput)

    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "email", "phone", "designation", "is_active"]

    def __init__(self, *args, creating=False, actor=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.creating = creating
        self.actor = actor
        self.fields["extra_permissions"].choices = capability_choices()
        if creating:
            self.fields["password1"].required = True
            self.fields["password2"].required = True
        else:
            del self.fields["password1"]
            del self.fields["password2"]
            inst = self.instance
            self.fields["role"].initial = inst.groups.first()
            self.fields["is_super_admin"].initial = inst.is_superuser
            self.fields["extra_permissions"].initial = list(
                inst.user_permissions.filter(content_type__app_label="core").values_list("codename", flat=True))
        if not (actor and actor.is_superuser):
            del self.fields["is_super_admin"]

    def clean(self):
        data = super().clean()
        if self.creating:
            p1, p2 = data.get("password1"), data.get("password2")
            if p1 and p1 != p2:
                self.add_error("password2", "Passwords do not match.")
            elif p1:
                validate_password(p1, User(username=data.get("username")))
        if self.instance.pk and self.actor and self.instance.pk == self.actor.pk:
            if not data.get("is_active"):
                self.add_error("is_active", "You cannot deactivate your own account.")
        return data

    def save(self, commit=True):
        user = super().save(commit=False)
        if self.creating:
            user.set_password(self.cleaned_data["password1"])
            user.must_change_password = True
        if "is_super_admin" in self.fields:
            user.is_superuser = self.cleaned_data.get("is_super_admin", False)
            user.is_staff = user.is_superuser
        user.save()
        role = self.cleaned_data.get("role")
        user.groups.set([role] if role else [])
        perms = Permission.objects.filter(content_type__app_label="core",
                                          codename__in=self.cleaned_data.get("extra_permissions") or [])
        user.user_permissions.set(perms)
        return user


class RoleForm(StyledFormMixin, forms.ModelForm):
    permissions = forms.MultipleChoiceField(required=False, widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = Group
        fields = ["name"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["permissions"].choices = capability_choices()
        if self.instance.pk:
            self.fields["permissions"].initial = list(self.instance.permissions.values_list("codename", flat=True))

    def save(self, commit=True):
        group = super().save()
        group.permissions.set(Permission.objects.filter(content_type__app_label="core",
                                                        codename__in=self.cleaned_data["permissions"]))
        return group


class AdminPasswordResetForm(StyledFormMixin, forms.Form):
    new_password1 = forms.CharField(label="New password", widget=forms.PasswordInput)
    new_password2 = forms.CharField(label="Confirm new password", widget=forms.PasswordInput)
    force_change = forms.BooleanField(required=False, initial=True, label="Require change at next login")

    def __init__(self, user, *args, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean(self):
        d = super().clean()
        if d.get("new_password1") != d.get("new_password2"):
            raise forms.ValidationError("Passwords do not match.")
        if d.get("new_password1"):
            validate_password(d["new_password1"], self.user)
        return d


class ProfileForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = User
        fields = ["first_name", "last_name", "email", "phone", "designation"]
