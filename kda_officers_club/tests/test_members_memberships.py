from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from finance.models import Due
from members.models import Member
from memberships import services as msvc
from memberships.models import MembershipRecord

from .base import PASSWORD, Fixtures


class MemberRegistrationTests(Fixtures, TestCase):
    def setUp(self):
        self.build_fixtures()
        self.client.login(username="membership", password=PASSWORD)

    def post_member(self, **extra):
        data = {"full_name": "Registered Via Form", "cnic": "4210122222222", "mobile": "0300-2222222", "gender": "M",
                "category": self.category.pk, "plan": self.plan.pk, "registration_date": timezone.localdate().isoformat(),
                "activate_now": "on", "start_date": timezone.localdate().isoformat(), "charge_fees": "on"}
        data.update(extra)
        return self.client.post(reverse("members:create"), data)

    def test_officer_without_approval_right_creates_pending_application(self):
        self.post_member()
        m = Member.objects.get(full_name="Registered Via Form")
        self.assertEqual(m.status, Member.PENDING)
        self.assertFalse(Due.objects.filter(member=m).exists())

    def test_register_through_form_generates_id_history_and_fees(self):
        self.client.logout()
        self.client.login(username="manager", password=PASSWORD)
        r = self.post_member()
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context["form"].errors)
        m = Member.objects.get(full_name="Registered Via Form")
        self.assertEqual(m.cnic, "42101-2222222-2")       # normalised
        self.assertEqual(m.mobile, "03002222222")
        self.assertTrue(m.member_id.startswith("KOC-"))
        self.assertEqual(m.status, Member.ACTIVE)
        self.assertEqual(m.membership_expiry, msvc.add_months(timezone.localdate(), 12) - timedelta(days=1))
        self.assertEqual(set(m.membership_records.values_list("action", flat=True)), {"REGISTERED", "APPROVED"})
        self.assertEqual(sum(d.amount for d in Due.objects.filter(member=m)), Decimal("22000"))

    def test_duplicate_cnic_rejected(self):
        r = self.post_member(cnic="42101-1111111-1")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Member.objects.filter(cnic="42101-1111111-1").count(), 1)

    def test_db_enforces_unique_cnic(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Member.objects.create(member_id="X-1", full_name="Dup", cnic="42101-1111111-1", mobile="03000000000",
                                  category=self.category, registration_date=date.today())

    def test_invalid_cnic_rejected(self):
        r = self.post_member(cnic="12345")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Member.objects.filter(full_name="Registered Via Form").exists())

    def test_search_by_id_name_cnic_phone(self):
        for q in (self.member.member_id, "Member One", "4210111111111", "03001111111"):
            r = self.client.get(reverse("members:list"), {"q": q})
            self.assertContains(r, self.member.member_id, msg_prefix=q)
        other = self.make_member("Test Member Two", mobile="03007777777")
        r = self.client.get(reverse("core:search"), {"q": "Test Member"})  # several hits -> results page
        self.assertContains(r, self.member.member_id)
        self.assertContains(r, other.member_id)
        r = self.client.get(reverse("core:search"), {"q": self.member.member_id})  # exact ID jumps to the profile
        self.assertRedirects(r, reverse("members:detail", args=[self.member.pk]))

    def test_update_is_audited(self):
        from audit.models import AuditLog
        r = self.client.get(reverse("members:edit", args=[self.member.pk]))
        form = r.context["form"]
        data = {k: (v.pk if hasattr(v, "pk") else v) for k, v in form.initial.items() if v is not None and k != "photo"}
        data["designation"] = "Director Planning"
        r = self.client.post(reverse("members:edit", args=[self.member.pk]), data)
        self.assertEqual(r.status_code, 302)
        self.member.refresh_from_db()
        self.assertEqual(self.member.designation, "Director Planning")
        log = AuditLog.objects.filter(action="MEMBER_UPDATED", object_id=str(self.member.pk)).latest("timestamp")
        self.assertIn("designation", log.changes)

    def test_archive_and_restore_keep_history(self):
        self.client.logout()
        self.client.login(username="manager", password=PASSWORD)
        self.client.post(reverse("members:archive", args=[self.member.pk]), {"reason": "Left the organisation"})
        self.member.refresh_from_db()
        self.assertTrue(self.member.is_archived)
        self.assertNotContains(self.client.get(reverse("members:list")), self.member.member_id)
        self.client.post(reverse("members:restore", args=[self.member.pk]), {"reason": "Rejoined"})
        self.member.refresh_from_db()
        self.assertFalse(self.member.is_archived)
        self.assertTrue(MembershipRecord.objects.filter(member=self.member).exists())


class MembershipLifecycleTests(Fixtures, TestCase):
    def setUp(self):
        self.build_fixtures()

    def test_expiry_calculation(self):
        self.assertEqual(msvc.add_months(date(2026, 1, 31), 1), date(2026, 2, 28))
        self.assertEqual(msvc.compute_expiry(self.plan, date(2026, 3, 1)), date(2027, 2, 28))

    def test_effective_status_is_date_based_without_auto_suspension(self):
        Member.objects.filter(pk=self.member.pk).update(membership_expiry=timezone.localdate() - timedelta(days=1))
        m = Member.objects.filter(pk=self.member.pk).effective_expired().get(pk=self.member.pk)
        self.assertEqual(m.status, Member.ACTIVE)            # stored status untouched (no automatic suspension)
        self.assertEqual(m.effective_status, Member.EXPIRED)
        self.assertEqual(Member.objects.with_effective_status(Member.EXPIRED).filter(pk=m.pk).count(), 1)
        self.assertIn(m, Member.objects.effective_expired())
        self.assertNotIn(m, Member.objects.effective_active())

    def test_expiring_within_windows(self):
        today = timezone.localdate()
        for days in (5, 14, 29, 45):
            mm = self.make_member(f"Exp {days}", mobile=f"0300{days:07d}")
            Member.objects.filter(pk=mm.pk).update(membership_expiry=today + timedelta(days=days))
        self.assertEqual(Member.objects.expiring_within(7).count(), 1)
        self.assertEqual(Member.objects.expiring_within(15).count(), 2)
        self.assertEqual(Member.objects.expiring_within(30).count(), 3)

    def test_renewal_extends_from_current_expiry_and_creates_due(self):
        old_expiry = self.member.membership_expiry
        msvc.renew_membership(self.member, self.admin)
        self.member.refresh_from_db()
        self.assertEqual(self.member.membership_expiry, msvc.compute_expiry(self.plan, old_expiry + timedelta(days=1)))
        self.assertTrue(Due.objects.filter(member=self.member, category__code="RENEWAL", amount=12000).exists())
        self.assertTrue(self.member.membership_records.filter(action="RENEWED").exists())

    def test_renewal_through_view(self):
        self.client.login(username="membership", password=PASSWORD)
        old = self.member.membership_expiry
        r = self.client.post(reverse("memberships:renew", args=[self.member.pk]),
                             {"plan": self.plan.pk, "charge_fee": "on", "reason": "Annual renewal"})
        self.assertEqual(r.status_code, 302)
        self.member.refresh_from_db()
        self.assertGreater(self.member.membership_expiry, old)
        from audit.models import AuditLog
        log = AuditLog.objects.filter(action="MEMBERSHIP_RENEWED").latest("timestamp")
        self.assertEqual(log.changes["expiry"]["to"], self.member.membership_expiry.isoformat())

    def test_renewal_after_lapse_starts_today(self):
        Member.objects.filter(pk=self.member.pk).update(membership_expiry=timezone.localdate() - timedelta(days=90))
        self.member.refresh_from_db()
        msvc.renew_membership(self.member, self.admin)
        self.member.refresh_from_db()
        self.assertEqual(self.member.membership_start, timezone.localdate())

    def test_suspend_requires_reason_and_reinstate(self):
        with self.assertRaises(ValidationError):
            msvc.suspend_membership(self.member, self.admin, "")
        msvc.suspend_membership(self.member, self.admin, "Dues outstanding")
        self.member.refresh_from_db()
        self.assertEqual(self.member.status, Member.SUSPENDED)
        msvc.reinstate_membership(self.member, self.admin, "Dues cleared")
        self.member.refresh_from_db()
        self.assertEqual(self.member.status, Member.ACTIVE)
        self.assertEqual(list(self.member.membership_records.order_by("created_at").values_list("action", flat=True))[-2:],
                         ["SUSPENDED", "REINSTATED"])

    def test_application_approval_flow(self):
        app = self.make_member("Applicant", mobile="03005555555", activate=False)
        self.assertEqual(app.status, Member.PENDING)
        self.assertFalse(Due.objects.filter(member=app).exists())
        msvc.approve_application(app, self.admin)
        app.refresh_from_db()
        self.assertEqual(app.status, Member.ACTIVE)
        self.assertEqual(Due.objects.filter(member=app).count(), 2)

    def test_membership_history_is_immutable(self):
        rec = self.member.membership_records.first()
        rec.reason = "tampered"
        with self.assertRaises(PermissionError):
            rec.save()
        with self.assertRaises(PermissionError):
            rec.delete()

    def test_member_id_counter_skips_legacy_ids(self):
        nxt = msvc.generate_member_id()
        num = int(nxt.split("-")[1])
        Member.objects.create(member_id=f"KOC-{num + 1:05d}", legacy_member_id=True, full_name="Legacy", mobile="03000000001",
                              category=self.category, registration_date=date.today())
        self.assertNotEqual(msvc.generate_member_id(), f"KOC-{num + 1:05d}")
