from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.models import Group
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from audit import services as audit
from audit.models import AuditLog
from core.permissions import require_cap
from core.utils import safe_next

from .forms import AdminPasswordResetForm, LoginForm, ProfileForm, RoleForm, StaffForm
from .models import LoginHistory, User
from .services import is_locked_out, record_login


def login_view(request):
    if request.user.is_authenticated:
        return redirect("core:dashboard")
    form = LoginForm(request.POST or None)
    error = None
    if request.method == "POST" and form.is_valid():
        username = form.cleaned_data["username"].strip()
        ip = getattr(request, "client_ip", None)
        if is_locked_out(username, ip):
            record_login(request, username, success=False, event="LOCKED")
            audit.log("LOGIN_BLOCKED", message=f"Login blocked (rate limit) for '{username}'", request=request)
            error = "Too many failed attempts. Please wait a few minutes before trying again."
        else:
            user = authenticate(request, username=username, password=form.cleaned_data["password"])
            if user is not None:
                login(request, user)
                record_login(request, username, user=user, success=True)
                audit.log("LOGIN", obj=user, user=user, request=request, message="User logged in")
                return redirect(safe_next(request, "core:dashboard") if request.POST.get("next") else "core:dashboard")
            record_login(request, username, success=False)
            target = User.objects.filter(username__iexact=username).first()
            audit.log("LOGIN_FAILED", obj=target, request=request, user=None,
                      message=f"Failed login for '{username}'")
            error = "Invalid username or password, or the account is inactive."
    return render(request, "accounts/login.html", {"form": form, "error": error, "next": request.GET.get("next", "")})


@require_POST
def logout_view(request):
    if request.user.is_authenticated:
        record_login(request, request.user.username, user=request.user, success=True, event="LOGOUT")
        audit.log("LOGOUT", obj=request.user, request=request)
    logout(request)
    messages.info(request, "You have been signed out.")
    return redirect("accounts:login")


@login_required
def password_change(request):
    form = PasswordChangeForm(request.user, request.POST or None)
    for f in form.fields.values():
        f.widget.attrs["class"] = "form-control"
    if request.method == "POST" and form.is_valid():
        user = form.save()
        user.must_change_password = False
        user.save(update_fields=["must_change_password"])
        update_session_auth_hash(request, user)
        audit.log("PASSWORD_CHANGED", obj=user)
        messages.success(request, "Your password has been changed.")
        return redirect("core:dashboard")
    return render(request, "accounts/password_change.html", {"form": form})


@login_required
def profile(request):
    form = ProfileForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        before = audit.snapshot(request.user, ["first_name", "last_name", "email", "phone", "designation"])
        form.save()
        audit.log("PROFILE_UPDATED", obj=request.user, changes=audit.diff(before, audit.snapshot(request.user, before.keys())))
        messages.success(request, "Profile updated.")
        return redirect("accounts:profile")
    history = request.user.login_history.all()[:10]
    return render(request, "accounts/profile.html", {"form": form, "history": history})


# ---------------------------------------------------------------- Staff management
@require_cap("manage_staff")
def staff_list(request):
    q = request.GET.get("q", "").strip()
    users = User.objects.prefetch_related("groups").order_by("-is_active", "first_name", "username")
    if q:
        users = users.filter(Q(username__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(email__icontains=q))
    status = request.GET.get("status")
    if status == "active":
        users = users.filter(is_active=True)
    elif status == "inactive":
        users = users.filter(is_active=False)
    roles = Group.objects.order_by("name")
    return render(request, "accounts/staff_list.html", {"users": users, "q": q, "roles": roles})


def _staff_form_view(request, user=None):
    creating = user is None
    if user and user.is_superuser and not request.user.is_superuser:
        messages.error(request, "Only a Super Administrator can edit a Super Administrator account.")
        return redirect("accounts:staff_list")
    form = StaffForm(request.POST or None, instance=user, creating=creating, actor=request.user)
    if request.method == "POST" and form.is_valid():
        before = None if creating else {
            **audit.snapshot(user, ["username", "first_name", "last_name", "email", "is_active", "is_superuser"]),
            "role": user.role_name,
            "permissions": sorted(user.user_permissions.values_list("codename", flat=True)),
        }
        saved = form.save()
        if creating:
            saved.created_by = request.user
            saved.save(update_fields=["created_by"])
            audit.log("STAFF_CREATED", obj=saved, changes={"role": saved.role_name})
            messages.success(request, f"Staff account '{saved.username}' created. They must change the password at first login.")
        else:
            after = {**audit.snapshot(saved, before.keys()), "role": saved.role_name,
                     "permissions": sorted(saved.user_permissions.values_list("codename", flat=True))}
            changes = audit.diff(before, after)
            action = "PERMISSIONS_CHANGED" if ("role" in changes or "permissions" in changes or "is_superuser" in changes) else "STAFF_UPDATED"
            audit.log(action, obj=saved, changes=changes)
            messages.success(request, "Staff account updated.")
        return redirect("accounts:staff_detail", pk=saved.pk)
    return render(request, "accounts/staff_form.html", {"form": form, "staff": user, "creating": creating})


@require_cap("manage_staff")
def staff_create(request):
    return _staff_form_view(request)


@require_cap("manage_staff")
def staff_edit(request, pk):
    return _staff_form_view(request, get_object_or_404(User, pk=pk))


@require_cap("manage_staff")
def staff_detail(request, pk):
    staff = get_object_or_404(User, pk=pk)
    logins = Paginator(staff.login_history.all(), 15).get_page(request.GET.get("lpage"))
    activities = Paginator(AuditLog.objects.filter(user=staff), 15).get_page(request.GET.get("apage"))
    perms = sorted(p for p in staff.get_all_permissions() if p.startswith("core."))
    return render(request, "accounts/staff_detail.html",
                  {"staff": staff, "logins": logins, "activities": activities, "perms": perms})


@require_cap("manage_staff")
@require_POST
def staff_toggle_active(request, pk):
    staff = get_object_or_404(User, pk=pk)
    if staff.pk == request.user.pk:
        messages.error(request, "You cannot deactivate your own account.")
    elif staff.is_superuser and not request.user.is_superuser:
        messages.error(request, "Only a Super Administrator can change a Super Administrator account.")
    else:
        staff.is_active = not staff.is_active
        staff.save(update_fields=["is_active"])
        audit.log("STAFF_ACTIVATED" if staff.is_active else "STAFF_DEACTIVATED", obj=staff)
        messages.success(request, f"Account {'activated' if staff.is_active else 'deactivated'}.")
    return redirect("accounts:staff_detail", pk=pk)


@require_cap("manage_staff")
def staff_reset_password(request, pk):
    staff = get_object_or_404(User, pk=pk)
    if staff.is_superuser and not request.user.is_superuser:
        messages.error(request, "Only a Super Administrator can reset a Super Administrator password.")
        return redirect("accounts:staff_detail", pk=pk)
    form = AdminPasswordResetForm(staff, request.POST or None)
    if request.method == "POST" and form.is_valid():
        staff.set_password(form.cleaned_data["new_password1"])
        staff.must_change_password = form.cleaned_data["force_change"]
        staff.save()
        audit.log("PASSWORD_RESET", obj=staff, message="Password reset by administrator")
        messages.success(request, "Password reset successfully.")
        return redirect("accounts:staff_detail", pk=pk)
    return render(request, "accounts/staff_reset_password.html", {"form": form, "staff": staff})


@require_cap("manage_staff")
def login_history(request):
    qs = LoginHistory.objects.select_related("user")
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(username_attempted__icontains=q)
    result = request.GET.get("result")
    if result == "failed":
        qs = qs.filter(success=False)
    elif result == "success":
        qs = qs.filter(success=True)
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    return render(request, "accounts/login_history.html", {"page": page, "q": q})


@require_cap("manage_staff")
def role_list(request):
    roles = Group.objects.order_by("name").prefetch_related("permissions", "user_set")
    return render(request, "accounts/role_list.html", {"roles": roles})


@require_cap("manage_staff")
def role_edit(request, pk=None):
    group = get_object_or_404(Group, pk=pk) if pk else None
    form = RoleForm(request.POST or None, instance=group)
    if request.method == "POST" and form.is_valid():
        before = sorted(group.permissions.values_list("codename", flat=True)) if group else []
        saved = form.save()
        after = sorted(saved.permissions.values_list("codename", flat=True))
        audit.log("ROLE_CREATED" if not group else "PERMISSIONS_CHANGED", obj=saved,
                  changes={"permissions": {"from": before, "to": after}})
        messages.success(request, f"Role '{saved.name}' saved.")
        return redirect("accounts:role_list")
    return render(request, "accounts/role_form.html", {"form": form, "role": group})
