from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models


class MembershipCategory(models.Model):
    """Configurable categories (e.g. Regular, Officer, Associate). Names are club policy."""

    name = models.CharField(max_length=80, unique=True)
    code = models.CharField(max_length=15, unique=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "membership categories"

    def __str__(self):
        return self.name


class MembershipPlan(models.Model):
    LIFETIME, ANNUAL, MONTHLY, CUSTOM = "LIFETIME", "ANNUAL", "MONTHLY", "CUSTOM"
    TYPE_CHOICES = [(LIFETIME, "Lifetime"), (ANNUAL, "Annual"), (MONTHLY, "Monthly"), (CUSTOM, "Custom")]

    name = models.CharField(max_length=100)
    category = models.ForeignKey(MembershipCategory, on_delete=models.PROTECT, related_name="plans")
    plan_type = models.CharField(max_length=10, choices=TYPE_CHOICES, default=ANNUAL)
    duration_months = models.PositiveIntegerField(null=True, blank=True,
                                                  help_text="Required for Custom plans. Ignored for Lifetime.")
    registration_fee = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"),
                                           validators=[MinValueValidator(0)])
    membership_fee = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"),
                                         validators=[MinValueValidator(0)])
    renewal_fee = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"),
                                      validators=[MinValueValidator(0)])
    benefits = models.TextField(blank=True)
    eligibility = models.TextField(blank=True)
    description = models.TextField(blank=True)
    validity_conditions = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["category__name", "name"]
        constraints = [models.UniqueConstraint(fields=["category", "name"], name="uniq_plan_per_category")]

    def __str__(self):
        return f"{self.name} ({self.category.name})"

    @property
    def months(self):
        if self.plan_type == self.LIFETIME:
            return None
        if self.plan_type == self.ANNUAL:
            return 12
        if self.plan_type == self.MONTHLY:
            return 1
        return self.duration_months or 12


class MembershipRecord(models.Model):
    """Immutable membership history: every lifecycle action is a new row."""

    REGISTERED, APPROVED, REJECTED = "REGISTERED", "APPROVED", "REJECTED"
    ACTIVATED, RENEWED, SUSPENDED = "ACTIVATED", "RENEWED", "SUSPENDED"
    REINSTATED, CANCELLED, EXPIRED, PLAN_CHANGED, MIGRATED = "REINSTATED", "CANCELLED", "EXPIRED", "PLAN_CHANGED", "MIGRATED"
    ACTION_CHOICES = [(a, a.replace("_", " ").title()) for a in (
        REGISTERED, APPROVED, REJECTED, ACTIVATED, RENEWED, SUSPENDED, REINSTATED, CANCELLED, EXPIRED,
        PLAN_CHANGED, MIGRATED)]

    member = models.ForeignKey("members.Member", on_delete=models.PROTECT, related_name="membership_records")
    action = models.CharField(max_length=15, choices=ACTION_CHOICES)
    category = models.ForeignKey(MembershipCategory, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    plan = models.ForeignKey(MembershipPlan, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    plan_name = models.CharField(max_length=120, blank=True)  # snapshot
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    previous_status = models.CharField(max_length=12, blank=True)
    new_status = models.CharField(max_length=12, blank=True)
    previous_expiry = models.DateField(null=True, blank=True)
    fee_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"))
    reason = models.TextField(blank=True)
    performed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def save(self, *args, **kwargs):
        if self.pk:
            raise PermissionError("Membership history records are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Membership history records cannot be deleted.")

    def __str__(self):
        return f"{self.member.member_id} {self.action} {self.created_at:%Y-%m-%d}"
