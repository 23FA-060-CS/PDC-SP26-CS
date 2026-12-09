"""Idempotent initial configuration: roles, permissions and configurable defaults.

Defaults created here (categories, payment types, facility types) are
SUGGESTIONS that the club administration must review and confirm in Settings.
No fees are created: all fees are 0 until the club enters its official tariff."""
from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import ClubSettings
from core.permissions import ROLE_MATRIX
from facilities.models import FacilityType
from finance.models import PaymentCategory, PaymentMethod
from memberships.models import MembershipCategory

PAYMENT_CATEGORIES = [
    ("Registration Fee", "REGISTRATION", False), ("Membership Fee", "MEMBERSHIP", True),
    ("Annual Renewal Fee", "RENEWAL", True), ("Monthly Membership Fee", "MONTHLY", True),
    ("Booking Charges", "BOOKING", True), ("Event Charges", "EVENT", True), ("Facility Charges", "FACILITY", True),
    ("Other Charges", "OTHER", True),
]
METHODS = [("Cash", False), ("Bank Transfer", True), ("Cheque", True)]
MEMBER_CATEGORIES = [
    ("Regular Member", "REG"), ("Officer Member", "OFF"), ("Associate Member", "ASSOC"), ("Retired Member", "RET"),
    ("Honorary Member", "HON"), ("Family Member", "FAM"), ("Dependent Member", "DEP"),
]
FACILITY_TYPES = [
    ("Banquet Hall", "fa-champagne-glasses"), ("Marriage Hall", "fa-ring"), ("Guest Room", "fa-bed"),
    ("Conference Room", "fa-chalkboard-user"), ("Sports Facility", "fa-table-tennis-paddle-ball"),
    ("Recreational Facility", "fa-person-swimming"), ("Other Venue", "fa-building"),
]


class Command(BaseCommand):
    help = "Create roles/permissions and default (to-be-confirmed) configuration. Safe to run repeatedly."

    @transaction.atomic
    def handle(self, *args, **opts):
        ClubSettings.load()
        for role, caps in ROLE_MATRIX.items():
            g, created = Group.objects.get_or_create(name=role)
            if created:  # never overwrite permissions an administrator has customised
                g.permissions.set(Permission.objects.filter(content_type__app_label="core", codename__in=caps))
                self.stdout.write(f"Role created: {role} ({len(caps)} permissions)")
        for name, code, partial in PAYMENT_CATEGORIES:
            PaymentCategory.objects.get_or_create(code=code, defaults={"name": name, "allow_partial": partial, "is_system": True})
        for name, ref in METHODS:
            PaymentMethod.objects.get_or_create(name=name, defaults={"requires_reference": ref})
        if not MembershipCategory.objects.exists():
            for name, code in MEMBER_CATEGORIES:
                MembershipCategory.objects.create(name=name, code=code,
                                                  description="Suggested default - confirm against club membership policy.")
        for name, icon in FACILITY_TYPES:
            FacilityType.objects.get_or_create(name=name, defaults={"icon": icon})
        self.stdout.write(self.style.SUCCESS("System setup complete. Review Settings to confirm club-specific policies and fees."))
