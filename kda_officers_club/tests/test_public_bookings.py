"""Public (non-member) bookings for facilities that are not members-only, e.g. Football and Tennis Court."""
import importlib
import uuid
from datetime import timedelta
from decimal import Decimal

from django.apps import apps as django_apps
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from bookings import services as bsvc
from bookings.models import Booking
from facilities.models import Facility, FacilityType, MaintenanceRecord
from finance import services as fsvc
from finance.models import Due, Payment, PaymentCategory
from finance.receipts import render_receipt_pdf
from reports.registry import REPORTS

from .base import PASSWORD, Fixtures

NAME, PHONE = "Ahmed Raza", "03211234567"


class PublicBookingBase(Fixtures):
    def setUp(self):
        self.build_fixtures()
        sports = FacilityType.objects.get(name="Sports Facility")
        # Open 24 h so "book right now" tests do not depend on the time the suite runs.
        self.court = Facility.objects.create(
            name="Football Court", facility_type=sports, capacity=22, charge_amount=Decimal("2000"),
            charge_unit=Facility.PER_HOUR, requires_approval=False, members_only=False, min_advance_hours=0,
            min_duration_minutes=60, max_duration_hours=3, max_advance_days=30)

    def public(self, start, end, facility=None, user=None, **kw):
        kw.setdefault("customer_name", NAME)
        kw.setdefault("contact_number", PHONE)
        return bsvc.create_booking(facility=facility or self.court, start=start, end=end, user=user or self.booking_officer,
                                   customer_type=Booking.NON_MEMBER, **kw)

    def now_slot(self, minutes_from_now=1, hours=1):
        s = (timezone.now() + timedelta(minutes=minutes_from_now)).replace(second=0, microsecond=0)
        return s, s + timedelta(hours=hours)


class NonMemberBookingServiceTests(PublicBookingBase, TestCase):
    def test_non_member_booking_stored_with_contact_and_charge(self):
        s, e = self.future(days=2, hour=17)
        b, _ = self.public(s, e)
        self.assertEqual((b.customer_type, b.member_id, b.customer_name, b.contact_number),
                         (Booking.NON_MEMBER, None, NAME, PHONE))
        self.assertEqual(b.status, Booking.CONFIRMED)
        self.assertEqual((b.customer_display, b.customer_ref), (NAME, "Non-member"))
        due = Due.objects.get(booking=b)
        self.assertIsNone(due.member_id)
        self.assertEqual((due.amount, due.payer_name, due.payer_ref), (Decimal("4000.00"), NAME, "Non-member"))

    def test_member_booking_still_works_on_public_facility(self):
        s, e = self.future(days=2, hour=17)
        b, _ = bsvc.create_booking(facility=self.court, member=self.member, start=s, end=e, user=self.booking_officer)
        self.assertEqual((b.customer_type, b.member, b.contact_number), (Booking.MEMBER, self.member, self.member.mobile))

    def test_non_member_details_required_and_strict(self):
        s, e = self.future(days=2, hour=17)
        for name, phone, field in [("", PHONE, "customer_name"), ("Ali123", PHONE, "customer_name"),
                                   (NAME, "", "contact_number"), (NAME, "0321123456", "contact_number"),
                                   (NAME, "032112345678", "contact_number"), (NAME, "+923211234567", "contact_number"),
                                   (NAME, "0321-1234567", "contact_number"), (NAME, "0321abcdefg", "contact_number"),
                                   (NAME, "04211234567", "contact_number")]:
            with self.assertRaises(ValidationError, msg=(name, phone)) as cm:
                self.public(s, e, customer_name=name, contact_number=phone)
            self.assertIn(field, cm.exception.message_dict)
        self.assertFalse(Booking.objects.filter(customer_type=Booking.NON_MEMBER).exists())

    def test_members_only_facility_rejects_non_members(self):
        s, e = self.future(days=3)
        with self.assertRaises(ValidationError) as cm:
            self.public(s, e, facility=self.hall)
        self.assertIn("accepts members only", " ".join(cm.exception.messages))
        # cannot be overridden on a single booking, even by a manager with a reason
        with self.assertRaises(ValidationError):
            self.public(s, e, facility=self.hall, user=self.manager, override_reason="walk-in")
        # member bookings on the members-only facility are unchanged
        b, _ = bsvc.create_booking(facility=self.hall, member=self.member, start=s, end=e, user=self.booking_officer)
        self.assertEqual(b.customer_type, Booking.MEMBER)

    def test_member_booking_needs_a_member(self):
        s, e = self.future(days=2, hour=17)
        with self.assertRaises(ValidationError) as cm:
            bsvc.create_booking(facility=self.court, start=s, end=e, user=self.booking_officer)
        self.assertIn("member", cm.exception.message_dict)

    def test_no_minimum_notice_allows_immediate_and_same_day(self):
        s, e = self.now_slot(1)
        b, _ = self.public(s, e)
        self.assertEqual(b.status, Booking.CONFIRMED)
        s2, e2 = self.now_slot(180)                            # later the same day (or just past midnight)
        self.public(s2, e2)
        # the setting is per facility: with 1 hour notice configured, the immediate slot needs an override
        self.court.min_advance_hours = 1
        self.court.save()
        s3, e3 = self.now_slot(400)
        self.public(s3, e3)                                    # far enough ahead
        s4, e4 = self.now_slot(10)
        s4 += timedelta(hours=8)
        e4 += timedelta(hours=8)
        self.court.min_advance_hours = 24
        self.court.save()
        with self.assertRaises(ValidationError) as cm:
            self.public(s4, e4)
        self.assertIn("advance notice", " ".join(cm.exception.messages))

    def test_past_start_still_refused(self):
        s, e = self.now_slot(-60)
        with self.assertRaises(ValidationError):
            self.public(s, e)


class PublicBookingRestrictionTests(PublicBookingBase, TestCase):
    """Every existing restriction applies to non-member bookings too."""

    def test_overlap_with_member_and_non_member_bookings_refused(self):
        s, e = self.future(days=4, hour=17)
        bsvc.create_booking(facility=self.court, member=self.member, start=s, end=e, user=self.booking_officer)
        with self.assertRaises(ValidationError) as cm:
            self.public(s + timedelta(minutes=30), e + timedelta(minutes=30))
        self.assertIn("Overlaps", " ".join(cm.exception.messages))
        s2, e2 = self.future(days=5, hour=17)
        self.public(s2, e2)
        with self.assertRaises(ValidationError):
            self.public(s2, e2, customer_name="Bilal Shah", contact_number="03001234567")
        with self.assertRaises(ValidationError):          # a manager override never allows a double booking
            self.public(s2, e2, user=self.manager, override_reason="VIP")

    def test_database_blocks_overlap_even_if_checks_are_bypassed(self):
        s, e = self.future(days=4, hour=17)
        self.public(s, e)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Booking.objects.create(reference="BKG-X-1", facility=self.court, customer_type=Booking.NON_MEMBER,
                                   customer_name="Other", contact_number=PHONE, start=s, end=e, status=Booking.CONFIRMED)

    def test_operating_hours_maintenance_capacity_and_duration(self):
        from datetime import time
        self.court.opening_time, self.court.closing_time = time(6), time(22)
        self.court.save()
        s, e = self.future(days=6, hour=21, hours=2)          # runs past 22:00
        with self.assertRaises(ValidationError) as cm:
            self.public(s, e)
        self.assertIn("operating hours", " ".join(cm.exception.messages))
        s, e = self.future(days=6, hour=17, hours=1)
        with self.assertRaises(ValidationError) as cm:
            self.public(s, e, guests=30)                       # capacity 22
        self.assertIn("capacity", " ".join(cm.exception.messages))
        with self.assertRaises(ValidationError) as cm:
            self.public(s, s + timedelta(minutes=30))           # minimum 60 minutes
        self.assertIn("Minimum duration", " ".join(cm.exception.messages))
        with self.assertRaises(ValidationError) as cm:
            self.public(s, s + timedelta(hours=4))               # maximum 3 hours
        self.assertIn("Maximum duration", " ".join(cm.exception.messages))
        MaintenanceRecord.objects.create(facility=self.court, title="Re-turfing", start_at=s - timedelta(hours=1),
                                         end_at=e + timedelta(hours=1))
        with self.assertRaises(ValidationError) as cm:
            self.public(s, e)
        self.assertIn("maintenance", " ".join(cm.exception.messages))
        self.court.status = Facility.MAINTENANCE
        self.court.save()
        with self.assertRaises(ValidationError):
            self.public(*self.future(days=8, hour=10))

    def test_approval_remains_configurable(self):
        self.court.requires_approval = True
        self.court.save()
        s, e = self.future(days=3, hour=10)
        b, _ = self.public(s, e)
        self.assertEqual(b.status, Booking.PENDING)
        bsvc.approve_booking(b, self.manager, "ok")
        b.refresh_from_db()
        self.assertEqual(b.status, Booking.CONFIRMED)
        self.assertTrue(b.history.filter(action="APPROVED").exists())

    def test_database_keeps_customer_fields_consistent(self):
        s, e = self.future(days=9)
        for kw in ({"customer_type": Booking.NON_MEMBER, "member": self.member, "customer_name": "X"},
                   {"customer_type": Booking.NON_MEMBER, "member": None, "customer_name": ""},
                   {"customer_type": Booking.MEMBER, "member": None, "customer_name": "X"}):
            with self.assertRaises(IntegrityError, msg=kw), transaction.atomic():
                Booking.objects.create(reference=f"BKG-C-{uuid.uuid4().hex[:6]}", facility=self.court, contact_number=PHONE,
                                       start=s, end=e, **kw)

    def test_cancel_and_edit_keep_non_member_details_valid(self):
        s, e = self.future(days=3, hour=10)
        b, _ = self.public(s, e)
        with self.assertRaises(ValidationError):
            bsvc.update_booking(b, self.booking_officer, start=s, end=e, guests=0, event_type="", charges=b.charges,
                                contact_number="12345", additional_requirements="")
        bsvc.update_booking(b, self.booking_officer, start=s, end=e, guests=10, event_type="Match", charges=b.charges,
                            contact_number="03451234567", additional_requirements="", customer_name="Ahmed Raza Khan")
        b.refresh_from_db()
        self.assertEqual((b.customer_name, b.contact_number, b.guests), ("Ahmed Raza Khan", "03451234567", 10))
        bsvc.cancel_booking(b, self.booking_officer, "Rain")
        self.assertTrue(Due.objects.get(booking=b).is_waived)


class NonMemberPaymentTests(PublicBookingBase, TestCase):
    def test_payment_receipt_and_balance_for_non_member_booking(self):
        b, _ = self.public(*self.future(days=2, hour=17))
        due = b.dues.get()
        cat = PaymentCategory.objects.get(code="BOOKING")
        p, _ = fsvc.record_payment(member=None, amount=Decimal("1500"), category=cat, method=self.cash, user=self.accounts,
                                   idempotency_key=uuid.uuid4().hex, due=due, finalize=True)
        self.assertIsNone(p.member_id)
        self.assertEqual((p.member_name, p.payer_ref, p.booking_id), (NAME, "Non-member", b.pk))
        b.refresh_from_db()
        self.assertEqual((b.paid_amount, b.balance, b.payment_status), (Decimal("1500"), Decimal("2500.00"), "PARTIAL"))
        pdf = render_receipt_pdf(p)
        self.assertTrue(pdf.startswith(b"%PDF-"))
        # a member cannot pay a non-member's booking charge, and a payment needs a member or a booking
        with self.assertRaises(ValidationError):
            fsvc.record_payment(member=self.member, amount=Decimal("100"), category=cat, method=self.cash, user=self.accounts,
                                idempotency_key=uuid.uuid4().hex, due=due)
        with self.assertRaises(ValidationError):
            fsvc.record_payment(member=None, amount=Decimal("100"), category=cat, method=self.cash, user=self.accounts,
                                idempotency_key=uuid.uuid4().hex)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Payment.objects.create(transaction_id="TXN-X", member=None, member_name="X", category=cat, method=self.cash,
                                   amount=1, recorded_by=self.accounts, idempotency_key="x")

    def test_payment_form_for_non_member_booking(self):
        b, _ = self.public(*self.future(days=2, hour=17))
        self.client.login(username="accounts", password=PASSWORD)
        url = reverse("finance:payment_create") + f"?booking={b.pk}"
        r = self.client.get(url)
        self.assertNotIn("member", r.context["form"].fields)
        self.assertContains(r, NAME)
        self.assertContains(r, "data-non-member-payer")
        r = self.client.post(url, {"due": b.dues.get().pk, "category": PaymentCategory.objects.get(code="BOOKING").pk,
                                   "method": self.cash.pk, "amount": "4000", "payment_date": timezone.localdate().isoformat(),
                                   "finalize": "on", "idempotency_key": uuid.uuid4().hex})
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context["form"].errors)
        p = Payment.objects.get(booking=b)
        self.assertEqual((p.member_name, p.status), (NAME, Payment.COMPLETED))
        for u in (reverse("finance:payment_detail", args=[p.pk]), reverse("finance:receipt", args=[p.pk]),
                  reverse("finance:payment_list"), reverse("finance:due_list") + "?show=all"):
            r = self.client.get(u)
            self.assertContains(r, NAME, msg_prefix=u)
            self.assertContains(r, "Non-member", msg_prefix=u)
        r = self.client.get(reverse("finance:receipt", args=[p.pk]) + "?format=pdf")
        self.assertEqual(r["Content-Type"], "application/pdf")


class PublicBookingViewTests(PublicBookingBase, TestCase):
    def setUp(self):
        super().setUp()
        self.client.login(username="bookings", password=PASSWORD)

    def post(self, **over):
        s, e = self.future(days=2, hour=17)
        data = {"facility": self.court.pk, "customer_type": "NON_MEMBER", "member": "", "customer_name": NAME,
                "contact_number": PHONE, "booking_date": s.date().isoformat(), "start_time": "17:00", "end_time": "18:00",
                "guests": 10, "event_type": "Friendly match"}
        data.update(over)
        return self.client.post(reverse("bookings:create"), data)

    def test_create_form_offers_customer_type_and_marks_public_facilities(self):
        r = self.client.get(reverse("bookings:create"))
        self.assertContains(r, 'value="NON_MEMBER"')
        self.assertContains(r, f'value="{self.court.pk}" data-public="1"')
        self.assertContains(r, f'value="{self.hall.pk}" data-public="0"')

    def test_non_member_booking_through_the_form(self):
        r = self.post()
        self.assertEqual(r.status_code, 302)
        b = Booking.objects.get(customer_name=NAME)
        self.assertEqual((b.customer_type, b.member_id, b.contact_number), (Booking.NON_MEMBER, None, PHONE))
        r = self.client.get(reverse("bookings:detail", args=[b.pk]))
        self.assertContains(r, 'data-customer-type="NON_MEMBER"')
        self.assertContains(r, "Non-member (public) booking")
        self.assertContains(self.client.get(reverse("bookings:confirmation", args=[b.pk])), f"{NAME} (Non-member)")
        lst = self.client.get(reverse("bookings:list") + "?customer_type=NON_MEMBER")
        self.assertContains(lst, b.reference)
        self.assertNotContains(self.client.get(reverse("bookings:list") + "?customer_type=MEMBER"), b.reference)
        self.assertContains(self.client.get(reverse("bookings:list") + "?q=Ahmed"), b.reference)
        csv = self.client.get(reverse("bookings:list") + "?export=csv").content.decode()
        self.assertIn("Customer type", csv)
        self.assertIn(f"Non-member,,{NAME},{PHONE}", csv)
        # global search finds the non-member by name (a single hit opens the booking directly)
        self.assertRedirects(self.client.get(reverse("core:search") + "?q=Ahmed+Raza"), reverse("bookings:detail", args=[b.pk]))

    def test_form_errors_for_bad_non_member_details(self):
        for over, field in [({"customer_name": ""}, "customer_name"), ({"customer_name": "Ali 2"}, "customer_name"),
                            ({"contact_number": ""}, "contact_number"), ({"contact_number": "0321123456"}, "contact_number"),
                            ({"contact_number": "032112345678"}, "contact_number"), ({"contact_number": "0321-1234567"}, "contact_number")]:
            r = self.post(**over)
            self.assertEqual(r.status_code, 200, over)
            self.assertIn(field, r.context["form"].errors, over)
        self.assertFalse(Booking.objects.filter(customer_type=Booking.NON_MEMBER).exists())

    def test_non_member_refused_on_members_only_facility_via_form(self):
        r = self.post(facility=self.hall.pk)
        self.assertEqual(r.status_code, 200)
        self.assertIn("customer_type", r.context["form"].errors)
        self.assertContains(r, "accepts members only")

    def test_member_booking_via_form_requires_member(self):
        r = self.post(customer_type="MEMBER", customer_name="")
        self.assertIn("member", r.context["form"].errors)
        r = self.post(customer_type="MEMBER", member=f"{self.member.member_id} - x", customer_name="", contact_number="")
        self.assertEqual(r.status_code, 302)
        b = Booking.objects.get(member=self.member)
        self.assertEqual((b.customer_type, b.customer_name, b.contact_number), (Booking.MEMBER, "", self.member.mobile))

    def test_edit_non_member_booking(self):
        self.post()
        b = Booking.objects.get(customer_name=NAME)
        url = reverse("bookings:edit", args=[b.pk])
        r = self.client.get(url)
        self.assertNotIn("member", r.context["form"].fields)
        self.assertTrue(r.context["form"].fields["customer_type"].disabled)
        s = timezone.localtime(b.start)
        base = {"customer_name": "Ahmed Raza", "contact_number": "0300", "booking_date": s.date().isoformat(),
                "start_time": "17:00", "end_time": "18:00", "guests": 5, "event_type": "", "charges": "4000"}
        r = self.client.post(url, base)
        self.assertIn("contact_number", r.context["form"].errors)
        r = self.client.post(url, {**base, "contact_number": "03331234567"})
        self.assertEqual(r.status_code, 302)
        b.refresh_from_db()
        self.assertEqual(b.contact_number, "03331234567")

    def test_availability_json_reports_members_only(self):
        s, _ = self.future(days=2, hour=17)
        q = f"?facility={self.hall.pk}&date={s.date()}&start=17:00&end=18:00&customer_type=NON_MEMBER"
        d = self.client.get(reverse("bookings:availability") + q).json()
        self.assertFalse(d["ok"])
        self.assertTrue(any("members only" in c for c in d["conflicts"]))
        d = self.client.get(reverse("bookings:availability") + q.replace(str(self.hall.pk), str(self.court.pk), 1)).json()
        self.assertTrue(d["ok"])


class PublicBookingReportTests(PublicBookingBase, TestCase):
    def test_reports_distinguish_member_and_non_member(self):
        s, e = self.future(days=2, hour=17)
        nb, _ = self.public(s, e)
        bsvc.create_booking(facility=self.court, member=self.member, start=s + timedelta(hours=3), end=e + timedelta(hours=3),
                            user=self.booking_officer)
        cat = PaymentCategory.objects.get(code="BOOKING")
        fsvc.record_payment(member=None, amount=Decimal("4000"), category=cat, method=self.cash, user=self.accounts,
                            idempotency_key=uuid.uuid4().hex, due=nb.dues.get(), finalize=True)
        f = {"date_from": timezone.localdate(), "date_to": timezone.localdate() + timedelta(days=5)}
        rep = REPORTS["bookings"]["fn"](dict(f))
        self.assertIn("Customer Type", rep["headers"])
        types = {r[2] for r in rep["rows"]}
        self.assertEqual(types, {"Member", "Non-member"})
        row = next(r for r in rep["rows"] if r[2] == "Non-member")
        self.assertEqual((row[3], row[4], row[5]), ("", NAME, PHONE))
        self.assertIn("1 member / 1 non-member", rep["totals"])
        fac = REPORTS["facility-bookings"]["fn"](dict(f))
        court = next(r for r in fac["rows"] if r[0] == "Football Court")
        self.assertEqual((court[2], court[3]), (1, 1))
        rev = REPORTS["booking-revenue"]["fn"](dict(f))
        court = next(r for r in rev["rows"] if r[0] == "Football Court")
        self.assertEqual(court[3], Decimal("4000"))           # from non-members
        mb = REPORTS["member-bookings"]["fn"](dict(f))
        self.assertTrue(all(r[2] == "Member" for r in mb["rows"]))
        dues = REPORTS["outstanding-dues"]["fn"]({})
        self.assertTrue(all(r[0] for r in dues["rows"]))
        self.client.login(username="admin", password=PASSWORD)
        for slug in ("bookings", "facility-bookings", "booking-revenue", "booking-cancellations", "outstanding-dues",
                     "daily-collections", "payment-history", "refunds-adjustments", "member-bookings"):
            for fmt in ("", "csv", "xlsx", "pdf"):
                r = self.client.get(reverse("reports:run", args=[slug]) + (f"?export={fmt}" if fmt else ""))
                self.assertEqual(r.status_code, 200, (slug, fmt))


class CourtSettingsMigrationTests(Fixtures, TestCase):
    def test_migration_opens_only_football_and_tennis(self):
        self.build_fixtures()
        sports = FacilityType.objects.get(name="Sports Facility")
        tennis = Facility.objects.create(name="Tennis Court", facility_type=sports, members_only=True, min_advance_hours=1)
        football = Facility.objects.create(name="Football Court", facility_type=sports, members_only=True, min_advance_hours=1)
        pool = Facility.objects.create(name="Swimming Pool", facility_type=sports, members_only=True, min_advance_hours=1)
        mig = importlib.import_module("facilities.migrations.0003_public_booking_sports_courts")
        mig.open_courts(django_apps, None)
        for f, expected in ((tennis, (False, 0)), (football, (False, 0)), (pool, (True, 1)), (self.hall, (True, 0))):
            f.refresh_from_db()
            self.assertEqual((f.members_only, f.min_advance_hours), expected, f.name)


class MalformedQueryParamTests(PublicBookingBase, TestCase):
    def test_payment_form_ignores_non_numeric_ids(self):
        self.client.login(username="accounts", password=PASSWORD)
        for q in ("?booking=undefined", "?due=abc", "?member=1x", "?booking=&due=&member="):
            self.assertEqual(self.client.get(reverse("finance:payment_create") + q).status_code, 200, q)
