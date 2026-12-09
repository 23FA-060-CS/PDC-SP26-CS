"""Shared fixtures for the CMIS test-suite (PostgreSQL required)."""
import io
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth.models import Group
from django.core.management import call_command
from django.utils import timezone

from accounts.models import User
from facilities.models import Facility, FacilityType
from finance.models import PaymentCategory, PaymentMethod
from members.models import Member
from memberships import services as msvc
from memberships.models import MembershipCategory, MembershipPlan

PASSWORD = "Test#Pass2026!"


class Fixtures:
    """Mixin used by TestCase and TransactionTestCase classes."""

    def build_fixtures(self):
        call_command("setup_system", stdout=io.StringIO())
        self.admin = self.make_user("admin", superuser=True)
        self.manager = self.make_user("manager", role="Club Manager")
        self.membership_officer = self.make_user("membership", role="Membership Officer")
        self.accounts = self.make_user("accounts", role="Accounts Officer")
        self.booking_officer = self.make_user("bookings", role="Booking Officer")
        self.reception = self.make_user("reception", role="Reception Staff")
        self.category = MembershipCategory.objects.get(code="REG")
        self.plan = MembershipPlan.objects.create(category=self.category, name="Test Annual", plan_type="ANNUAL",
                                                  registration_fee=Decimal("10000"), membership_fee=Decimal("12000"),
                                                  renewal_fee=Decimal("12000"))
        self.cash = PaymentMethod.objects.get(name="Cash")
        self.cheque = PaymentMethod.objects.get(name="Cheque")
        self.hall = Facility.objects.create(
            name="Test Hall", facility_type=FacilityType.objects.get(name="Banquet Hall"), capacity=200,
            charge_amount=Decimal("50000"), charge_unit=Facility.PER_BOOKING, opening_time=time(8), closing_time=time(23, 59),
            setup_buffer_minutes=30, cleanup_buffer_minutes=30, requires_approval=False, min_duration_minutes=60,
            max_advance_days=365)
        self.member = self.make_member("Test Member One", "42101-1111111-1", "03001111111")

    def make_user(self, username, role=None, superuser=False):
        u = User.objects.create_user(username=username, password=PASSWORD, first_name=username.title(),
                                     is_superuser=superuser, is_staff=superuser)
        if role:
            u.groups.set([Group.objects.get(name=role)])
        return u

    def make_member(self, name, cnic="", mobile="03009999999", activate=True, start=None, plan=None):
        plan = plan or self.plan
        m = Member(full_name=name, cnic=cnic, mobile=mobile, category=plan.category, plan=plan,
                   registration_date=start or timezone.localdate())
        msvc.register_member(m, self.admin, activate=activate, start_date=start or timezone.localdate())
        m.refresh_from_db()
        return m

    def future(self, days=10, hour=18, hours=2):
        d = timezone.localdate() + timedelta(days=days)
        start = timezone.make_aware(datetime.combine(d, time(hour)))
        return start, start + timedelta(hours=hours)
