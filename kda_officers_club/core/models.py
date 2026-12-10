from django.conf import settings
from django.db import models, transaction
from django.utils import timezone

from .validators import validate_image_file


class Capability(models.Model):
    """Holder for the application's custom permissions (no table is created).

    Roles are Django Groups that are granted these permissions. Every view
    checks permissions on the server; the UI only hides what is not allowed.
    """

    class Meta:
        managed = False
        default_permissions = ()
        permissions = [
            ("view_members", "View member registry"),
            ("manage_members", "Register and edit members"),
            ("archive_members", "Archive / restore members"),
            ("view_sensitive", "View unmasked sensitive data (CNIC, DOB)"),
            ("manage_memberships", "Renew / suspend / reinstate / cancel memberships"),
            ("approve_applications", "Approve or reject membership applications"),
            ("manage_membership_config", "Configure membership categories and plans"),
            ("issue_cards", "Generate and reissue membership cards"),
            ("view_finance", "View payments and dues"),
            ("record_payment", "Record payments (pending finalisation)"),
            ("finalize_payment", "Finalise payments and issue receipts"),
            ("reverse_payment", "Reverse payments and issue refunds"),
            ("manage_finance_config", "Configure payment categories and methods"),
            ("view_bookings", "View bookings and calendar"),
            ("manage_bookings", "Create and edit bookings"),
            ("approve_bookings", "Approve / reject bookings"),
            ("override_booking_rules", "Override booking restrictions with a reason"),
            ("manage_facilities", "Configure facilities"),
            ("view_visitors", "View visitor records"),
            ("manage_visitors", "Register visitors and member check-ins"),
            ("view_reports", "View operational reports"),
            ("view_financial_reports", "View financial reports"),
            ("manage_staff", "Manage staff accounts and roles"),
            ("view_audit", "View audit logs"),
            ("manage_settings", "Manage system settings"),
            ("manage_backups", "Create and verify backups"),
            ("import_members", "Upload member import files"),
            ("approve_imports", "Approve member imports"),
            ("send_announcements", "Post administrative announcements"),
        ]


class ClubSettings(models.Model):
    """Singleton holding configurable club information and policy defaults.

    Values marked "CONFIRM" in the admin manual are configurable defaults that
    the club administration must confirm against official club policy.
    """

    club_name = models.CharField(max_length=150, default="KDA Officers Club")
    short_name = models.CharField(max_length=30, default="KDA OC")
    logo = models.ImageField(upload_to="branding/", blank=True, validators=[validate_image_file])
    address = models.TextField(blank=True, default="")
    phone = models.CharField(max_length=50, blank=True, default="")
    email = models.EmailField(blank=True, default="")
    website = models.CharField(max_length=120, blank=True, default="")
    currency = models.CharField(max_length=10, default="PKR")

    member_id_prefix = models.CharField(max_length=10, default="KOC")
    member_id_digits = models.PositiveSmallIntegerField(default=5)

    receipt_header_note = models.CharField(max_length=200, blank=True, default="")
    receipt_footer = models.TextField(blank=True, default="This is a computer-generated receipt.")
    card_title = models.CharField(max_length=60, default="MEMBERSHIP CARD")
    card_footer = models.CharField(max_length=150, blank=True, default="This card is the property of the club. If found, please return.")
    card_accent_color = models.CharField(max_length=7, default="#C9A54C")

    expiry_alert_days = models.CharField(
        max_length=50, default="30,15,7",
        help_text="Comma-separated days before expiry that trigger alerts.")
    dues_alert_days = models.PositiveIntegerField(default=30, help_text="Alert for dues overdue by this many days.")
    booking_reminder_days = models.PositiveIntegerField(default=2)

    visitor_cnic_required = models.BooleanField(default=False, help_text="Require CNIC when registering a visitor.")
    allow_future_registration_date = models.BooleanField(
        "Allow future-dated member registration dates", default=False,
        help_text="Authorised exception: when ticked, staff may enter a registration date later than today.")
    visitor_retention_days = models.PositiveIntegerField(default=730, help_text="Visitor records older than this can be purged.")

    backup_retention_days = models.PositiveIntegerField(default=30)
    backup_min_keep = models.PositiveIntegerField(default=7)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Club settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    @property
    def expiry_alert_day_list(self):
        out = []
        for part in self.expiry_alert_days.split(","):
            part = part.strip()
            if part.isdigit():
                out.append(int(part))
        return sorted(set(out), reverse=True) or [30, 15, 7]

    def __str__(self):
        return self.club_name


class Counter(models.Model):
    """Gap-free, concurrency-safe sequence generator (row locked per use)."""

    name = models.CharField(max_length=60, unique=True)
    value = models.PositiveBigIntegerField(default=0)

    @classmethod
    def next(cls, name, start=0):
        with transaction.atomic():
            obj, _ = cls.objects.select_for_update().get_or_create(name=name, defaults={"value": start})
            obj.value += 1
            obj.save(update_fields=["value"])
            return obj.value

    @classmethod
    def ensure_at_least(cls, name, value):
        with transaction.atomic():
            obj, _ = cls.objects.select_for_update().get_or_create(name=name, defaults={"value": 0})
            if obj.value < value:
                obj.value = value
                obj.save(update_fields=["value"])


def yearly_reference(prefix, digits=5):
    year = timezone.localdate().year
    n = Counter.next(f"{prefix}-{year}")
    return f"{prefix}-{year}-{n:0{digits}d}"


class BackupRecord(models.Model):
    AUTO, MANUAL = "AUTO", "MANUAL"
    filename = models.CharField(max_length=255, unique=True)
    kind = models.CharField(max_length=10, choices=[(AUTO, "Automatic"), (MANUAL, "Manual")], default=MANUAL)
    size_bytes = models.BigIntegerField(default=0)
    sha256 = models.CharField(max_length=64, blank=True)
    encrypted = models.BooleanField(default=True)
    mirrored = models.BooleanField(default=False)
    verified = models.BooleanField(default=False)
    verified_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, default="OK")
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
