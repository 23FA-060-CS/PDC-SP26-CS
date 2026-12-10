from decimal import Decimal

from django.conf import settings
from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateTimeRangeField, RangeOperators
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Func, Q, Sum
from django.utils import timezone


class TsTzRange(Func):
    function = "TSTZRANGE"
    output_field = DateTimeRangeField()


class Booking(models.Model):
    PENDING, CONFIRMED, REJECTED, CANCELLED, COMPLETED = "PENDING", "CONFIRMED", "REJECTED", "CANCELLED", "COMPLETED"
    STATUS_CHOICES = [(PENDING, "Pending approval"), (CONFIRMED, "Confirmed"), (REJECTED, "Rejected"),
                      (CANCELLED, "Cancelled"), (COMPLETED, "Completed")]
    ACTIVE_STATUSES = (PENDING, CONFIRMED)
    MEMBER, NON_MEMBER = "MEMBER", "NON_MEMBER"
    CUSTOMER_TYPES = [(MEMBER, "Member"), (NON_MEMBER, "Non-member")]

    reference = models.CharField(max_length=30, unique=True)
    facility = models.ForeignKey("facilities.Facility", on_delete=models.PROTECT, related_name="bookings")
    customer_type = models.CharField(max_length=10, choices=CUSTOMER_TYPES, default=MEMBER, db_index=True)
    # Set for member bookings only. Non-member (public) bookings keep the customer's details on the booking itself.
    member = models.ForeignKey("members.Member", null=True, blank=True, on_delete=models.PROTECT, related_name="bookings")
    customer_name = models.CharField(max_length=150, blank=True, help_text="Non-member bookings only")
    contact_number = models.CharField(max_length=20)
    start = models.DateTimeField(db_index=True)
    end = models.DateTimeField()
    guests = models.PositiveIntegerField(default=0)
    event_type = models.CharField(max_length=100, blank=True)
    charges = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0"), validators=[MinValueValidator(0)])
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=PENDING, db_index=True)
    additional_requirements = models.TextField(blank=True)
    handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="bookings_handled")
    override_reason = models.TextField(blank=True)
    overridden_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    decision_reason = models.TextField(blank=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    reminder_sent = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-start"]
        constraints = [
            models.CheckConstraint(condition=Q(end__gt=models.F("start")), name="booking_end_after_start"),
            # A member booking always names a member; a non-member booking never does and must carry a name.
            models.CheckConstraint(
                condition=(Q(customer_type="MEMBER", member__isnull=False)
                           | (Q(customer_type="NON_MEMBER", member__isnull=True) & ~Q(customer_name=""))),
                name="booking_customer_consistent"),
            # Database-level guarantee: no two CONFIRMED bookings may overlap on the same facility,
            # even if two devices submit at exactly the same moment.
            ExclusionConstraint(
                name="booking_no_confirmed_overlap",
                expressions=[(TsTzRange("start", "end"), RangeOperators.OVERLAPS), ("facility", RangeOperators.EQUAL)],
                condition=Q(status="CONFIRMED"),
            ),
        ]
        indexes = [models.Index(fields=["facility", "start", "end"])]

    def __str__(self):
        return self.reference

    @property
    def is_member_booking(self):
        return self.customer_type == self.MEMBER

    @property
    def customer_display(self):
        """Name of whoever made the booking: the member, or the non-member customer."""
        return self.member.full_name if self.member_id else self.customer_name

    @property
    def customer_ref(self):
        """Member ID for member bookings; 'Non-member' otherwise (for lists, exports and reports)."""
        return self.member.member_id if self.member_id else "Non-member"

    @property
    def booking_date(self):
        return timezone.localtime(self.start).date()

    @property
    def paid_amount(self):
        from finance.models import Payment, PaymentAdjustment
        paid = self.payments.filter(status__in=Payment.COUNTED_STATUSES).aggregate(s=Sum("amount"))["s"] or Decimal("0")
        refunds = PaymentAdjustment.objects.filter(payment__booking=self, adjustment_type="REFUND",
                                                   payment__status__in=Payment.COUNTED_STATUSES).aggregate(s=Sum("amount"))["s"] or Decimal("0")
        return paid - refunds

    @property
    def balance(self):
        return max(self.charges - self.paid_amount, Decimal("0"))

    @property
    def payment_status(self):
        paid = self.paid_amount
        if self.charges <= 0:
            return "PAID" if paid >= 0 else "UNPAID"
        if paid >= self.charges:
            return "PAID"
        if paid > 0:
            return "PARTIAL"
        return "UNPAID"

    @property
    def duration_hours(self):
        return round((self.end - self.start).total_seconds() / 3600, 2)


class BookingHistory(models.Model):
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name="history")
    action = models.CharField(max_length=30)
    details = models.JSONField(default=dict, blank=True)
    reason = models.TextField(blank=True)
    performed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def save(self, *args, **kwargs):
        if self.pk:
            raise PermissionError("Booking history entries are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Booking history entries cannot be deleted.")
