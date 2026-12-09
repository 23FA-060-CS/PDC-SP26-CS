from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Staff account. Roles are Django Groups; permissions are core capabilities."""

    phone = models.CharField(max_length=30, blank=True)
    designation = models.CharField(max_length=100, blank=True)
    must_change_password = models.BooleanField(default=False)
    created_by = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["first_name", "last_name", "username"]

    @property
    def display_name(self):
        return self.get_full_name() or self.username

    @property
    def role_name(self):
        if self.is_superuser:
            return "Super Administrator"
        names = [g.name for g in self.groups.all()]
        return ", ".join(names) if names else "No role"

    def __str__(self):
        return self.display_name


class LoginHistory(models.Model):
    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="login_history")
    username_attempted = models.CharField(max_length=150)
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    success = models.BooleanField(default=False)
    event = models.CharField(max_length=20, default="LOGIN")  # LOGIN, LOGOUT, LOCKED

    class Meta:
        ordering = ["-timestamp"]
        indexes = [models.Index(fields=["username_attempted", "timestamp"]),
                   models.Index(fields=["ip_address", "timestamp"])]
