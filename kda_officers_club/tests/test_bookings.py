import threading
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

from bookings import services as bsvc
from bookings.models import Booking
from facilities.models import Facility, MaintenanceRecord
from finance.models import Due

from .base import PASSWORD, Fixtures


class BookingRuleTests(Fixtures, TestCase):
    def setUp(self):
        self.build_fixtures()

    def book(self, start, end, user=None, facility=None, **kw):
        return bsvc.create_booking(facility=facility or self.hall, member=self.member, start=start, end=end,
                                   user=user or self.booking_officer, **kw)

    def test_create_confirmed_booking_with_due(self):
        s, e = self.future()
        b, _ = self.book(s, e, guests=100)
        self.assertEqual(b.status, Booking.CONFIRMED)
        self.assertRegex(b.reference, r"^BKG-\d{4}-\d{5}$")
        self.assertEqual(b.charges, Decimal("50000.00"))
        due = Due.objects.get(booking=b)
        self.assertEqual(due.amount, Decimal("50000.00"))
        h = b.history.get(action="CREATED")
        h.reason = "tampered"
        with self.assertRaises(PermissionError):
            h.save()
        with self.assertRaises(PermissionError):
            h.delete()

    def test_exact_overlap_rejected(self):
        s, e = self.future()
        self.book(s, e)
        with self.assertRaises(ValidationError):
            self.book(s, e)

    def test_partial_overlap_rejected(self):
        s, e = self.future()
        self.book(s, e)
        with self.assertRaises(ValidationError):
            self.book(s + timedelta(hours=1), e + timedelta(hours=1))

    def test_buffer_enforced_between_back_to_back_bookings(self):
        s, e = self.future()                          # 18:00-20:00, hall has 30+30 min buffers
        self.book(s, e)
        with self.assertRaises(ValidationError):      # starts 20:30 -> inside the 60 min combined buffer
            self.book(e + timedelta(minutes=30), e + timedelta(hours=2))
        b, _ = self.book(e + timedelta(minutes=60), e + timedelta(hours=2))
        self.assertEqual(b.status, Booking.CONFIRMED)

    def test_other_facility_not_affected(self):
        s, e = self.future()
        self.book(s, e)
        other = Facility.objects.create(name="Other Room", facility_type=self.hall.facility_type, charge_amount=0, requires_approval=False)
        b, _ = self.book(s, e, facility=other)
        self.assertEqual(b.status, Booking.CONFIRMED)

    def test_cancelled_booking_frees_slot_and_waives_unpaid_due(self):
        s, e = self.future()
        b, _ = self.book(s, e)
        with self.assertRaises(ValidationError):
            bsvc.cancel_booking(b, self.booking_officer, "")
        bsvc.cancel_booking(b, self.booking_officer, "Member request")
        self.assertTrue(Due.objects.get(booking=b).is_waived)
        b2, _ = self.book(s, e)
        self.assertEqual(b2.status, Booking.CONFIRMED)

    def test_database_constraint_blocks_overlap_even_if_application_check_bypassed(self):
        s, e = self.future()
        b, _ = self.book(s, e)
        clone = Booking(reference="BKG-TEST-1", facility=self.hall, member=self.member, start=s + timedelta(minutes=10),
                        end=e, status=Booking.CONFIRMED, contact_number="0300")
        with self.assertRaises(IntegrityError), transaction.atomic():
            clone.save()

    def test_rule_violations_need_authorised_override_with_reason(self):
        s, e = self.future(hour=2)                    # 02:00 - outside opening hours
        with self.assertRaises(ValidationError):
            self.book(s, e)
        with self.assertRaises(ValidationError):      # booking officer lacks override permission
            self.book(s, e, override_reason="VIP function")
        with self.assertRaises(ValidationError):      # manager without a reason
            self.book(s, e, user=self.manager)
        b, _ = self.book(s, e, user=self.manager, override_reason="Committee-approved late function")
        self.assertEqual(b.override_reason, "Committee-approved late function")
        self.assertEqual(b.overridden_by, self.manager)

    def test_override_cannot_bypass_double_booking(self):
        s, e = self.future()
        self.book(s, e)
        with self.assertRaises(ValidationError):
            self.book(s, e, user=self.manager, override_reason="Please allow")

    def test_maintenance_blocks_booking(self):
        s, e = self.future()
        MaintenanceRecord.objects.create(facility=self.hall, title="AC repair", start_at=s - timedelta(hours=1),
                                         end_at=e + timedelta(hours=1), blocks_bookings=True)
        with self.assertRaises(ValidationError):
            self.book(s, e)

    def test_capacity_and_past_booking_rules(self):
        s, e = self.future()
        with self.assertRaises(ValidationError):
            self.book(s, e, guests=500)
        ps, pe = self.future(days=-2)
        with self.assertRaises(ValidationError):
            self.book(ps, pe)

    def test_approval_workflow_and_conflicting_pending_requests(self):
        self.hall.requires_approval = True
        self.hall.save()
        s, e = self.future()
        b1, _ = self.book(s, e)
        b2, check = self.book(s, e)
        self.assertEqual(b1.status, Booking.PENDING)
        self.assertTrue(check.warnings)                       # warned that another request exists
        bsvc.approve_booking(b1, self.manager)
        with self.assertRaises(ValidationError):
            bsvc.approve_booking(b2, self.manager)            # slot now taken
        bsvc.reject_booking(b2, self.manager, "Slot already allocated")
        b2.refresh_from_db()
        self.assertEqual(b2.status, Booking.REJECTED)

    def test_reschedule_checks_conflicts(self):
        s, e = self.future()
        b1, _ = self.book(s, e)
        b2, _ = self.book(s + timedelta(days=1), e + timedelta(days=1))
        with self.assertRaises(ValidationError):
            bsvc.update_booking(b2, self.booking_officer, start=s, end=e, guests=0, event_type="", charges=b2.charges,
                                contact_number="", additional_requirements="")

    def test_charge_calculation(self):
        self.hall.charge_unit = Facility.PER_HOUR
        self.hall.charge_amount = Decimal("1000")
        s, e = self.future(hours=3)
        self.assertEqual(bsvc.calculate_charges(self.hall, s, e + timedelta(minutes=10)), Decimal("4000.00"))

    def test_calendar_and_availability_views(self):
        s, e = self.future()
        b, _ = self.book(s, e)
        self.client.login(username="bookings", password=PASSWORD)
        for view in ("day", "week", "month"):
            r = self.client.get(reverse("bookings:calendar"), {"view": view, "date": s.date().isoformat()})
            self.assertContains(r, self.hall.name, msg_prefix=view)
        r = self.client.get(reverse("bookings:availability"), {"facility": self.hall.pk, "date": s.date().isoformat(),
                                                              "start": "19:00", "end": "21:00"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["ok"])


class ConcurrentBookingTests(Fixtures, TransactionTestCase):
    """Two office devices try to book the same slot at the same instant."""

    def setUp(self):
        self.build_fixtures()

    def test_simultaneous_bookings_only_one_succeeds(self):
        s, e = self.future()
        barrier = threading.Barrier(2)
        results = []

        def attempt(user):
            try:
                barrier.wait()
                b, _ = bsvc.create_booking(facility=self.hall, member=self.member, start=s, end=e, user=user)
                results.append(("ok", b.pk))
            except ValidationError as ex:
                results.append(("rejected", str(ex)))
            finally:
                connection.close()

        threads = [threading.Thread(target=attempt, args=(u,)) for u in (self.booking_officer, self.manager)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(r[0] for r in results), ["ok", "rejected"])
        self.assertEqual(Booking.objects.filter(facility=self.hall, status=Booking.CONFIRMED).count(), 1)
