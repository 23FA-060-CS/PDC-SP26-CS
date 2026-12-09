import io
import shutil
import tempfile
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, transaction
from django.db.utils import DatabaseError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook, load_workbook

from audit.models import AuditLog
from audit import services as audit
from imports import services as isvc
from imports.models import ImportBatch, ImportRow
from members.cards import issue_card
from members.models import Member
from memberships import services as msvc
from visitors.models import Visit, Visitor

from .base import PASSWORD, Fixtures

MEDIA = tempfile.mkdtemp(prefix="kda-test-media-")


def xlsx(rows):
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@override_settings(MEDIA_ROOT=MEDIA)
class ImportTests(Fixtures, TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.build_fixtures()
        self.client.login(username="admin", password=PASSWORD)

    def upload(self, content, name="members.xlsx"):
        r = self.client.post(reverse("imports:upload"), {"file": SimpleUploadedFile(name, content)})
        self.assertEqual(r.status_code, 302, r.content[:500])
        return ImportBatch.objects.latest("pk")

    def test_template_download(self):
        r = self.client.get(reverse("imports:template"))
        self.assertEqual(r.status_code, 200)
        wb = load_workbook(io.BytesIO(r.content))
        headers = [c.value for c in wb.active[1]]
        self.assertIn("Full Name", " ".join(str(h) for h in headers))

    def test_full_import_flow_preserves_legacy_ids_and_detects_problems(self):
        rows = [
            ["Member ID", "Full Name", "CNIC", "Mobile", "Category", "Registration Date", "Expiry", "Status"],
            ["OLD-0007", "Legacy Officer", "42101-5555555-5", "0300-5555555", "Regular Member", "15/03/2015", "2027-06-30", "Active"],
            ["", "New Without Id", "", "03006666666", "REG", "2024-01-01", "", "Expired"],
            ["", "Duplicate Cnic", "42101-1111111-1", "03007777777", "Regular Member", "", "", ""],   # matches existing member
            ["", "Bad Row", "123", "", "Unknown Category", "31/31/2020", "", "Weird"],
            ["OLD-0007", "Same Id In File", "", "03008888888", "Regular Member", "", "", ""],          # duplicate in file
        ]
        batch = self.upload(xlsx(rows))
        self.assertEqual(batch.status, ImportBatch.UPLOADED)
        mapping = isvc.auto_map(batch.headers)
        self.assertEqual(mapping["member_id"], "Member ID")
        self.assertEqual(mapping["membership_expiry"], "Expiry")
        r = self.client.post(reverse("imports:mapping", args=[batch.pk]), {f"map_{k}": v for k, v in mapping.items()})
        self.assertEqual(r.status_code, 302)
        batch.refresh_from_db()
        self.assertEqual(batch.status, ImportBatch.VALIDATED)
        self.assertEqual((batch.valid_rows, batch.invalid_rows, batch.duplicate_rows), (2, 1, 2))
        bad = batch.rows.get(row_number=5)
        self.assertTrue(any("CNIC" in e for e in bad.errors))
        before = Member.objects.count()
        r = self.client.post(reverse("imports:approve", args=[batch.pk]))
        self.assertEqual(r.status_code, 302)
        batch.refresh_from_db()
        self.assertEqual(batch.imported_rows, 2)
        self.assertEqual(Member.objects.count(), before + 2)
        legacy = Member.objects.get(member_id="OLD-0007")
        self.assertTrue(legacy.legacy_member_id)
        self.assertEqual(legacy.cnic, "42101-5555555-5")
        self.assertEqual(legacy.registration_date.isoformat(), "2015-03-15")
        self.assertTrue(legacy.membership_records.filter(action="MIGRATED").exists())
        self.assertEqual(Member.objects.get(full_name="New Without Id").status, Member.EXPIRED)
        # existing member untouched
        self.assertEqual(Member.objects.get(cnic="42101-1111111-1").full_name, "Test Member One")
        self.assertTrue(AuditLog.objects.filter(action="MEMBERS_IMPORTED").exists())

    def test_csv_import_and_non_spreadsheet_rejected(self):
        csv_bytes = b"Full Name,Mobile,Category\nCsv Person,03001231234,REG\n"
        batch = self.upload(csv_bytes, "m.csv")
        self.assertEqual(len(batch.headers), 3)
        n = ImportBatch.objects.count()
        r = self.client.post(reverse("imports:upload"), {"file": SimpleUploadedFile("evil.exe", b"MZ...")})
        self.assertRedirects(r, reverse("imports:list"), fetch_redirect_response=False)
        self.assertEqual(ImportBatch.objects.count(), n)

    def test_import_requires_approval_permission(self):
        batch = self.upload(xlsx([["Full Name", "Mobile", "Category"], ["P", "03001231234", "REG"]]))
        self.client.logout()
        self.client.login(username="membership", password=PASSWORD)   # can import, cannot approve
        r = self.client.post(reverse("imports:approve", args=[batch.pk]))
        self.assertEqual(r.status_code, 403)


class AuditImmutabilityTests(Fixtures, TestCase):
    def setUp(self):
        self.build_fixtures()

    def test_python_level_guard(self):
        entry = audit.log("TEST_EVENT", obj=self.member, user=self.admin, changes={"d": timezone.localdate()})
        entry.message = "changed"
        with self.assertRaises(Exception):
            entry.save()
        with self.assertRaises(Exception):
            entry.delete()
        with self.assertRaises(Exception):
            AuditLog.objects.all().delete()

    def test_database_trigger_blocks_raw_sql(self):
        entry = audit.log("TEST_EVENT", obj=self.member, user=self.admin)
        table = AuditLog._meta.db_table
        for sql in (f"UPDATE {table} SET message='x' WHERE id=%s", f"DELETE FROM {table} WHERE id=%s"):
            with self.assertRaises(DatabaseError), transaction.atomic(), connection.cursor() as c:
                c.execute(sql, [entry.pk])
        self.assertTrue(AuditLog.objects.filter(pk=entry.pk).exists())

    def test_audit_list_filters_and_export(self):
        audit.log("TEST_EVENT", obj=self.member, user=self.admin)
        self.client.login(username="admin", password=PASSWORD)
        r = self.client.get(reverse("audit:list"), {"action": "TEST_EVENT"})
        self.assertContains(r, "TEST_EVENT")
        self.assertContains(r, self.member.member_id)
        r = self.client.get(reverse("audit:list"), {"export": "csv"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/csv", r["Content-Type"])


@override_settings(MEDIA_ROOT=MEDIA)
class CardAndVisitorTests(Fixtures, TestCase):
    def setUp(self):
        self.build_fixtures()

    def test_card_verification_shows_limited_info(self):
        card = issue_card(self.member, self.admin)
        r = self.client.get(reverse("verify_card", args=[card.token]))       # public, no login
        self.assertContains(r, self.member.member_id)
        self.assertNotContains(r, "1111111")                                 # no CNIC
        self.assertNotContains(r, "03001111111")                             # no phone
        msvc.suspend_membership(self.member, self.admin, "test")
        r = self.client.get(reverse("verify_card", args=[card.token]))
        self.assertContains(r, "Suspended")
        new = issue_card(self.member, self.admin, "Lost card")
        r = self.client.get(reverse("verify_card", args=[card.token]))
        self.assertContains(r, "superseded")
        r = self.client.get(reverse("verify_card", args=["not-a-token"]))
        self.assertEqual(r.status_code, 200)
        self.client.login(username="admin", password=PASSWORD)
        r = self.client.get(reverse("members:card_pdf", args=[self.member.pk, new.pk]))
        self.assertTrue(r.content.startswith(b"%PDF-"))

    def test_visitor_registration_pass_and_exit(self):
        self.client.login(username="reception", password=PASSWORD)
        data = {"full_name": "Guest Person", "phone": "0321-1234567", "cnic": "42201-7654321-1",
                "visiting_member": self.member.member_id, "purpose": "Lunch", "vehicle_number": "", "remarks": ""}
        r = self.client.post(reverse("visitors:create"), data)
        self.assertEqual(r.status_code, 302)
        v = Visit.objects.get()
        self.assertRegex(v.pass_number, r"^VP-\d{4}-\d+")
        self.assertEqual(v.visiting_member, self.member)
        self.client.post(reverse("visitors:create"), data)                      # repeat visitor -> same person, new visit
        self.assertEqual(Visitor.objects.count(), 1)
        self.assertEqual(Visit.objects.count(), 2)
        self.assertContains(self.client.get(reverse("visitors:pass", args=[v.pk])), v.pass_number)
        self.client.post(reverse("visitors:exit", args=[v.pk]))
        v.refresh_from_db()
        self.assertIsNotNone(v.exit_at)


class ReportTests(Fixtures, TestCase):
    def setUp(self):
        self.build_fixtures()
        self.client.login(username="admin", password=PASSWORD)

    def test_every_report_runs_and_exports(self):
        from reports.registry import REPORTS
        for slug in REPORTS:
            url = reverse("reports:run", args=[slug])
            self.assertEqual(self.client.get(url).status_code, 200, slug)
            for fmt, ctype in (("csv", "text/csv"), ("xlsx", "spreadsheetml"), ("pdf", "application/pdf")):
                r = self.client.get(url, {"export": fmt})
                self.assertEqual(r.status_code, 200, f"{slug} {fmt}")
                self.assertIn(ctype, r["Content-Type"], f"{slug} {fmt}")

    def test_membership_expiry_report_content(self):
        Member.objects.filter(pk=self.member.pk).update(membership_expiry=timezone.localdate() + timedelta(days=5))
        r = self.client.get(reverse("reports:run", args=["upcoming-expirations"]))
        self.assertContains(r, self.member.member_id)

    def test_csv_formula_injection_guard(self):
        from core.exports import export_csv
        resp = export_csv("t", ["A"], [["=HYPERLINK(\"x\")"]])
        self.assertIn(b"'=HYPERLINK", resp.content)
