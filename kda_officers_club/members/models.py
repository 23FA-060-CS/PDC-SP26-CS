from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from core.validators import (cnic_format_validator, person_name_validator, pk_mobile_validator,
                             validate_document_file, validate_image_file)


def member_photo_path(instance, filename):
    ext = filename.rsplit(".", 1)[-1].lower()
    return f"protected/members/photos/{instance.member_id}_{timezone.now():%Y%m%d%H%M%S}.{ext}"


def member_doc_path(instance, filename):
    import uuid
    ext = filename.rsplit(".", 1)[-1].lower()
    return f"protected/members/docs/{instance.member.member_id}/{uuid.uuid4().hex}.{ext}"


class MemberQuerySet(models.QuerySet):
    def not_archived(self):
        return self.filter(is_archived=False)

    def effective_active(self, today=None):
        today = today or timezone.localdate()
        return self.filter(status=Member.ACTIVE).filter(Q(membership_expiry__isnull=True) | Q(membership_expiry__gte=today))

    def effective_expired(self, today=None):
        today = today or timezone.localdate()
        return self.filter(Q(status=Member.EXPIRED) | Q(status=Member.ACTIVE, membership_expiry__lt=today))

    def expiring_within(self, days, today=None):
        from datetime import timedelta
        today = today or timezone.localdate()
        return self.filter(status=Member.ACTIVE, membership_expiry__gte=today,
                           membership_expiry__lte=today + timedelta(days=days))

    def with_effective_status(self, status, today=None):
        if status == "ACTIVE":
            return self.effective_active(today)
        if status == "EXPIRED":
            return self.effective_expired(today)
        return self.filter(status=status)


class Member(models.Model):
    PENDING, ACTIVE, EXPIRED, SUSPENDED, CANCELLED, REJECTED = "PENDING", "ACTIVE", "EXPIRED", "SUSPENDED", "CANCELLED", "REJECTED"
    STATUS_CHOICES = [(PENDING, "Pending Approval"), (ACTIVE, "Active"), (EXPIRED, "Expired"),
                      (SUSPENDED, "Suspended"), (CANCELLED, "Cancelled"), (REJECTED, "Rejected")]
    GENDER_CHOICES = [("M", "Male"), ("F", "Female"), ("O", "Other")]
    RETIREMENT_CHOICES = [("", "Not applicable"), ("SERVING", "Serving"), ("RETIRED", "Retired")]

    member_id = models.CharField("Member ID", max_length=30, unique=True)
    # Personal
    full_name = models.CharField(max_length=150, db_index=True, validators=[person_name_validator])
    father_name = models.CharField(max_length=150, blank=True)
    photo = models.ImageField(upload_to=member_photo_path, blank=True, validators=[validate_image_file])
    cnic = models.CharField("CNIC", max_length=15, blank=True, db_index=True, validators=[cnic_format_validator])
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=1, choices=GENDER_CHOICES, blank=True)
    mobile = models.CharField(max_length=20, db_index=True, validators=[pk_mobile_validator])
    alt_mobile = models.CharField("Alternative contact", max_length=20, blank=True, validators=[pk_mobile_validator])
    email = models.EmailField(blank=True)
    address = models.TextField("Residential address", blank=True)
    # Official
    designation = models.CharField(max_length=120, blank=True)
    department = models.CharField(max_length=120, blank=True)
    organization = models.CharField(max_length=150, blank=True)
    service_number = models.CharField(max_length=50, blank=True)
    rank_grade = models.CharField("Rank / Grade", max_length=50, blank=True)
    retirement_status = models.CharField(max_length=10, choices=RETIREMENT_CHOICES, blank=True)
    sponsoring_officer = models.CharField(max_length=150, blank=True)
    # Membership
    category = models.ForeignKey("memberships.MembershipCategory", on_delete=models.PROTECT, related_name="members")
    plan = models.ForeignKey("memberships.MembershipPlan", null=True, blank=True, on_delete=models.PROTECT, related_name="members")
    registration_date = models.DateField(default=timezone.localdate)
    membership_start = models.DateField(null=True, blank=True)
    membership_expiry = models.DateField(null=True, blank=True, db_index=True, help_text="Leave blank for lifetime membership.")
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=PENDING, db_index=True)
    # Additional
    emergency_contact_name = models.CharField(max_length=150, blank=True)
    emergency_contact_phone = models.CharField(max_length=20, blank=True, validators=[pk_mobile_validator])
    emergency_contact_relation = models.CharField(max_length=50, blank=True)
    family_information = models.TextField(blank=True)
    notes = models.TextField("Administrative notes", blank=True)
    # Lifecycle
    is_archived = models.BooleanField(default=False, db_index=True)
    archived_at = models.DateTimeField(null=True, blank=True)
    archived_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    archive_reason = models.TextField(blank=True)
    legacy_member_id = models.BooleanField(default=False, help_text="Member ID migrated from existing records.")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = MemberQuerySet.as_manager()

    class Meta:
        ordering = ["member_id"]
        constraints = [
            models.UniqueConstraint(fields=["cnic"], condition=~Q(cnic=""), name="uniq_member_cnic_nonblank",
                                    violation_error_code="duplicate_cnic",
                                    violation_error_message="A member with this CNIC is already registered."),
        ]
        indexes = [models.Index(fields=["status", "membership_expiry"])]

    def __str__(self):
        return f"{self.member_id} - {self.full_name}"

    @property
    def effective_status(self):
        if self.status == self.ACTIVE and self.membership_expiry and self.membership_expiry < timezone.localdate():
            return self.EXPIRED
        return self.status

    @property
    def effective_status_label(self):
        return dict(self.STATUS_CHOICES).get(self.effective_status, self.effective_status)

    @property
    def days_to_expiry(self):
        if not self.membership_expiry:
            return None
        return (self.membership_expiry - timezone.localdate()).days

    @property
    def is_lifetime(self):
        return self.membership_expiry is None and self.status in (self.ACTIVE, self.SUSPENDED)

    @property
    def initials(self):
        parts = [p for p in self.full_name.split() if p]
        return "".join(p[0] for p in parts[:2]).upper() or "?"


class Dependent(models.Model):
    member = models.ForeignKey(Member, on_delete=models.CASCADE, related_name="dependents")
    full_name = models.CharField(max_length=150)
    relationship = models.CharField(max_length=50)
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=1, choices=Member.GENDER_CHOICES, blank=True)
    cnic = models.CharField("CNIC / B-Form", max_length=15, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    is_card_holder = models.BooleanField(default=False, help_text="Dependent is entitled to club facilities card.")
    notes = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["full_name"]

    def __str__(self):
        return f"{self.full_name} ({self.relationship})"


class MemberDocument(models.Model):
    DOC_TYPES = [("CNIC", "CNIC Copy"), ("SERVICE_CARD", "Service Card"), ("APPLICATION", "Application Form"),
                 ("PHOTO", "Photograph"), ("NOTIFICATION", "Office Notification"), ("OTHER", "Other")]

    member = models.ForeignKey(Member, on_delete=models.CASCADE, related_name="documents")
    title = models.CharField(max_length=150)
    doc_type = models.CharField(max_length=20, choices=DOC_TYPES, default="OTHER")
    file = models.FileField(upload_to=member_doc_path, validators=[validate_document_file])
    original_name = models.CharField(max_length=255, blank=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-uploaded_at"]

    def __str__(self):
        return self.title


class MembershipCard(models.Model):
    """Each issued card. Reissuing deactivates the previous card; the QR code
    carries the random token, so superseded cards verify as invalid."""

    member = models.ForeignKey(Member, on_delete=models.PROTECT, related_name="cards")
    card_number = models.CharField(max_length=40, unique=True)
    token = models.CharField(max_length=40, unique=True)
    issued_at = models.DateTimeField(auto_now_add=True)
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    valid_until = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    reissue_reason = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-issued_at"]

    def __str__(self):
        return self.card_number


class MemberCheckIn(models.Model):
    member = models.ForeignKey(Member, on_delete=models.PROTECT, related_name="checkins")
    check_in_at = models.DateTimeField(default=timezone.now, db_index=True)
    check_out_at = models.DateTimeField(null=True, blank=True)
    guests_count = models.PositiveSmallIntegerField(default=0)
    remarks = models.CharField(max_length=255, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-check_in_at"]
