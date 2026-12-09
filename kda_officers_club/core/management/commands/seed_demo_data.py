"""Demo / training data. NEVER run on the production database after go-live.
All demo fees are illustrative placeholders, not KDA Officers Club policy."""
import random
import uuid
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from bookings import services as bsvc
from bookings.models import Booking
from facilities.models import Facility, FacilityType, MaintenanceRecord
from finance import services as fsvc
from finance.models import PaymentCategory, PaymentMethod
from members.models import Dependent, Member
from memberships import services as msvc
from memberships.models import MembershipCategory, MembershipPlan
from visitors.models import Visit, Visitor
from core.models import yearly_reference

FIRST = ["Ahmed", "Ali", "Usman", "Bilal", "Hamza", "Imran", "Faisal", "Kamran", "Tariq", "Saad", "Ayesha", "Fatima", "Sana",
         "Hira", "Zainab", "Nadia", "Rabia", "Omar", "Junaid", "Asad", "Shahid", "Naveed", "Adeel", "Farhan", "Saima", "Mehwish"]
LAST = ["Khan", "Siddiqui", "Qureshi", "Sheikh", "Malik", "Hussain", "Raza", "Abbasi", "Baig", "Jafri", "Ansari", "Chaudhry", "Mirza", "Zaidi"]
DESIG = ["Director", "Deputy Director", "Assistant Director", "Executive Engineer", "Town Planner", "Chief Engineer", "Accounts Officer", "Estate Officer"]
DEPTS = ["Engineering", "Town Planning", "Estate Management", "Finance & Accounts", "Land Management", "Administration"]


class Command(BaseCommand):
    help = "Load demonstration data for training (illustrative fees; not club policy)."

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="Run even if members already exist.")
        parser.add_argument("--members", type=int, default=80)

    def handle(self, *args, **o):
        if Member.objects.exists() and not o["force"]:
            raise CommandError("Members already exist. Demo data is for empty training databases only (use --force to override).")
        call_command("setup_system")
        random.seed(42)
        with transaction.atomic():
            admin = self._staff()
            plans = self._plans()
            facilities = self._facilities()
            members = self._members(admin, plans, o["members"])
            self._payments(admin, members)
            self._bookings(admin, members, facilities)
            self._visitors(admin, members)
        self.stdout.write(self.style.SUCCESS("Demo data loaded. Demo staff passwords: 'DemoPass#2026' (change before any real use)."))

    def _staff(self):
        admin, created = User.objects.get_or_create(username="admin", defaults={
            "first_name": "System", "last_name": "Administrator", "is_superuser": True, "is_staff": True, "designation": "IT Administrator"})
        if created:
            admin.set_password("DemoPass#2026")
            admin.save()
        for uname, first, last, role in [("manager", "Kashif", "Rehman", "Club Manager"), ("membership", "Sadia", "Noor", "Membership Officer"),
                                         ("accounts", "Waqar", "Ahmed", "Accounts Officer"), ("bookings", "Rizwan", "Ali", "Booking Officer"),
                                         ("reception", "Amna", "Javed", "Reception Staff")]:
            u, c = User.objects.get_or_create(username=uname, defaults={"first_name": first, "last_name": last, "designation": role})
            if c:
                u.set_password("DemoPass#2026")
                u.save()
                u.groups.set([Group.objects.get(name=role)])
        return admin

    def _plans(self):
        cats = {c.code: c for c in MembershipCategory.objects.all()}
        spec = [("REG", "Annual Regular", "ANNUAL", 25000, 12000, 12000), ("OFF", "Annual Officer", "ANNUAL", 30000, 15000, 15000),
                ("OFF", "Officer Lifetime", "LIFETIME", 50000, 150000, 0), ("ASSOC", "Associate Annual", "ANNUAL", 20000, 18000, 18000),
                ("RET", "Retired Annual", "ANNUAL", 0, 6000, 6000), ("HON", "Honorary", "LIFETIME", 0, 0, 0),
                ("FAM", "Family Monthly", "MONTHLY", 5000, 2500, 2500)]
        plans = []
        for code, name, ptype, reg, fee, ren in spec:
            p, _ = MembershipPlan.objects.get_or_create(category=cats[code], name=name, defaults={
                "plan_type": ptype, "registration_fee": reg, "membership_fee": fee, "renewal_fee": ren,
                "description": "DEMO plan with illustrative fees - replace with official club tariff.",
                "benefits": "Access to club facilities; booking privileges"})
            plans.append(p)
        return plans

    def _facilities(self):
        t = {x.name: x for x in FacilityType.objects.all()}
        spec = [("Grand Banquet Hall", "Banquet Hall", 500, 150000, "PER_BOOKING", time(10), time(23, 59), 60, 60, True, "Ground floor, East wing"),
                ("Marquee Lawn", "Marriage Hall", 800, 200000, "PER_BOOKING", time(16), time(23, 59), 120, 120, True, "Main lawn"),
                ("Guest Room 101", "Guest Room", 2, 8000, "PER_DAY", None, None, 0, 120, False, "Guest block, 1st floor"),
                ("Guest Room 102", "Guest Room", 3, 9500, "PER_DAY", None, None, 0, 120, False, "Guest block, 1st floor"),
                ("Executive Conference Room", "Conference Room", 30, 5000, "PER_HOUR", time(8), time(22), 15, 15, False, "Admin block"),
                ("Tennis Court", "Sports Facility", 4, 1500, "PER_HOUR", time(6), time(22), 0, 0, False, "Sports complex"),
                ("Swimming Pool (Family Slot)", "Recreational Facility", 40, 3000, "PER_HOUR", time(7), time(21), 0, 30, False, "Sports complex")]
        out = []
        for name, typ, cap, charge, unit, o, c, sb, cb, appr, loc in spec:
            f, _ = Facility.objects.get_or_create(name=name, defaults=dict(
                facility_type=t[typ], capacity=cap, charge_amount=charge, charge_unit=unit, opening_time=o, closing_time=c,
                setup_buffer_minutes=sb, cleanup_buffer_minutes=cb, requires_approval=appr, location=loc, advance_percent=25 if appr else 0,
                min_duration_minutes=60, max_advance_days=365, description="DEMO facility - configure actual details and tariff.",
                booking_rules="Demo rules: advance payment confirms the booking; cancellations within 7 days are subject to club policy."))
            out.append(f)
        now = timezone.now()
        MaintenanceRecord.objects.get_or_create(facility=out[5], title="Court resurfacing", defaults={
            "start_at": now + timedelta(days=10), "end_at": now + timedelta(days=13), "status": "SCHEDULED", "description": "Annual resurfacing"})
        return out

    def _members(self, admin, plans, n):
        today = timezone.localdate()
        members = []
        for i in range(n):
            plan = random.choice(plans)
            name = f"{random.choice(FIRST)} {random.choice(LAST)}"
            reg_date = today - timedelta(days=random.randint(0, 720))
            m = Member(full_name=name, father_name=f"{random.choice(FIRST)} {random.choice(LAST)}",
                       cnic=f"42{random.randint(100, 999)}-{random.randint(1000000, 9999999)}-{random.randint(1, 9)}",
                       date_of_birth=today - timedelta(days=random.randint(30 * 365, 65 * 365)), gender=random.choice("MMMF"),
                       mobile=f"03{random.randint(0, 4)}{random.randint(10000000, 99999999)}", email=f"{name.lower().replace(' ', '.')}{i}@example.com",
                       address=f"House {random.randint(1, 300)}, Block {random.choice('ABCDEFG')}, Gulshan-e-Iqbal, Karachi",
                       designation=random.choice(DESIG), department=random.choice(DEPTS), organization="Karachi Development Authority",
                       rank_grade=f"BPS-{random.randint(17, 21)}", category=plan.category, plan=plan, registration_date=reg_date,
                       emergency_contact_name=f"{random.choice(FIRST)} {random.choice(LAST)}", emergency_contact_phone="03001234567",
                       emergency_contact_relation=random.choice(["Spouse", "Brother", "Son"]))
            roll = random.random()
            if roll < 0.08:
                msvc.register_member(m, admin)  # pending application
            else:
                msvc.register_member(m, admin, activate=True, start_date=reg_date)
                m.refresh_from_db()
                if roll > 0.95:
                    msvc.suspend_membership(m, admin, "Demo: dues outstanding beyond policy limit")
                elif roll > 0.92:
                    msvc.cancel_membership(m, admin, "Demo: member resigned")
                elif m.membership_expiry and random.random() < 0.15:
                    # make some memberships expire soon for alert demo
                    Member.objects.filter(pk=m.pk).update(membership_expiry=today + timedelta(days=random.choice([3, 6, 12, 20, 28])))
            Member.objects.filter(pk=m.pk).update(created_at=timezone.make_aware(datetime.combine(reg_date, time(10))))
            if random.random() < 0.4:
                Dependent.objects.create(member=m, full_name=f"{random.choice(FIRST)} {m.full_name.split()[-1]}",
                                         relationship=random.choice(["Spouse", "Son", "Daughter"]), is_card_holder=True)
            members.append(Member.objects.get(pk=m.pk))
        return members

    def _payments(self, admin, members):
        methods = list(PaymentMethod.objects.all())
        for m in members:
            for due in m.dues.all():
                if random.random() < 0.8:
                    method = random.choice(methods)
                    amount = due.amount if (random.random() < 0.85 or not due.category.allow_partial) else (due.amount / 2).quantize(Decimal("1"))
                    p, _ = fsvc.record_payment(member=m, amount=amount, category=due.category, method=method, user=admin,
                                               idempotency_key=uuid.uuid4().hex, due=due, finalize=True,
                                               payment_date=min(timezone.localdate(), due.due_date + timedelta(days=random.randint(0, 10))),
                                               reference_number="CHQ-%06d" % random.randint(1, 999999) if method.requires_reference else "")
        # a reversal and a refund for demonstration
        from finance.models import Payment
        ps = list(Payment.objects.filter(status="COMPLETED")[:2])
        if len(ps) == 2:
            fsvc.reverse_payment(ps[0], admin, "Demo: entered against the wrong member")
            fsvc.refund_payment(ps[1], admin, Decimal("1000"), "Demo: partial refund of overcharge")

    def _bookings(self, admin, members, facilities):
        methods = list(PaymentMethod.objects.filter(is_active=True))
        active = [m for m in members if m.status == "ACTIVE"]
        tz = timezone.get_current_timezone()
        today = timezone.localdate()
        events = ["Wedding Reception", "Walima", "Birthday", "Official Meeting", "Seminar", "Family Dinner", "Training"]
        for i in range(70):
            f = random.choice(facilities)
            day = today + timedelta(days=random.randint(-150, 60))
            if f.charge_unit == "PER_DAY":
                start = timezone.make_aware(datetime.combine(day, time(14)), tz)
                end = start + timedelta(days=random.randint(1, 3), hours=-2)
            else:
                open_h = f.opening_time.hour if f.opening_time else 8
                h = random.randint(open_h, max(open_h, 19))
                start = timezone.make_aware(datetime.combine(day, time(h)), tz)
                end = start + timedelta(hours=random.randint(1, 4))
                if f.closing_time and end.astimezone(tz).time() > f.closing_time or end.date() != start.date():
                    continue
            m = random.choice(active)
            try:
                b, _ = bsvc.create_booking(facility=f, member=m, start=start, end=end, user=admin, guests=random.randint(1, max(1, f.capacity)),
                                           event_type=random.choice(events), override_reason="Demo historical data" if start < timezone.now() else "Demo data")
            except ValidationError:
                continue
            r = random.random()
            try:
                if b.status == Booking.PENDING and r < 0.75:
                    bsvc.approve_booking(b, admin, "Demo approval", override_reason="Demo data")
                elif b.status == Booking.PENDING and r < 0.82:
                    bsvc.reject_booking(b, admin, "Demo: date reserved for club function")
            except ValidationError:
                continue
            b.refresh_from_db()
            if b.status == Booking.CONFIRMED and random.random() < 0.12:
                bsvc.cancel_booking(b, admin, "Demo: member request")
                continue
            due = b.dues.first()
            if due and b.status == Booking.CONFIRMED and random.random() < 0.8:
                amt = due.amount if (start < timezone.now() or random.random() < 0.4) else (due.amount * Decimal("0.25")).quantize(Decimal("1"))
                fsvc.record_payment(member=m, amount=amt, category=due.category, method=random.choice(methods), user=admin,
                                    reference_number="TXN-%08d" % random.randint(1, 99999999),
                                    idempotency_key=uuid.uuid4().hex, due=due, finalize=True,
                                    payment_date=min(timezone.localdate(), timezone.localtime(start).date() - timedelta(days=5)))
            if b.status == Booking.CONFIRMED and b.end < timezone.now():
                bsvc.complete_booking(b, admin)

    def _visitors(self, admin, members):
        now = timezone.now()
        for i in range(40):
            v, _ = Visitor.objects.get_or_create(full_name=f"{random.choice(FIRST)} {random.choice(LAST)}", phone=f"0321{random.randint(1000000, 9999999)}")
            entry = now - timedelta(days=random.randint(0, 40), hours=random.randint(0, 8))
            Visit.objects.create(visitor=v, visiting_member=random.choice(members), purpose=random.choice(["Meeting member", "Event guest", "Delivery", "Official visit"]),
                                 pass_number=yearly_reference("VP"), entry_at=entry, exit_at=None if i < 3 else entry + timedelta(hours=2), recorded_by=admin)
