import os
import shutil
import tempfile
import threading
import uuid
from decimal import Decimal
from pathlib import Path

import psycopg2
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse

from core import backup
from core.models import BackupRecord, yearly_reference
from finance import services as fsvc
from finance.models import Due, Payment
from members.models import Member

from .base import PASSWORD, Fixtures

PASS = "unit-test-backup-passphrase"


def run_parallel(fn, args_list):
    barrier = threading.Barrier(len(args_list))
    results = []

    def worker(*args):
        try:
            barrier.wait()
            results.append(("ok", fn(*args)))
        except ValidationError as e:
            results.append(("rejected", " ".join(e.messages)))
        finally:
            connection.close()

    threads = [threading.Thread(target=worker, args=a) for a in args_list]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


class BackupRestoreTests(Fixtures, TransactionTestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="kda-bk-"))
        self.override = override_settings(BACKUP_DIR=str(self.tmp / "primary"), BACKUP_MIRROR_DIR=str(self.tmp / "mirror"),
                                          BACKUP_PASSPHRASE=PASS, MEDIA_ROOT=str(self.tmp / "media"))
        self.override.enable()
        self.build_fixtures()

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_encrypt_decrypt_roundtrip_and_wrong_passphrase(self):
        src = self.tmp / "plain.bin"
        src.write_bytes(os.urandom(3 * 1024 * 1024 + 17))
        backup.encrypt_file(src, self.tmp / "enc.kdabak", PASS)
        self.assertNotEqual((self.tmp / "enc.kdabak").read_bytes()[:64], src.read_bytes()[:64])
        backup.decrypt_file(self.tmp / "enc.kdabak", self.tmp / "dec.bin", PASS)
        self.assertEqual((self.tmp / "dec.bin").read_bytes(), src.read_bytes())
        with self.assertRaises(backup.BackupError):
            backup.decrypt_file(self.tmp / "enc.kdabak", self.tmp / "bad.bin", "wrong passphrase")

    def test_truncated_file_detected(self):
        src = self.tmp / "plain.bin"
        src.write_bytes(os.urandom(200000))
        backup.encrypt_file(src, self.tmp / "enc.kdabak", PASS)
        data = (self.tmp / "enc.kdabak").read_bytes()
        (self.tmp / "trunc.kdabak").write_bytes(data[:-40])
        with self.assertRaises(backup.BackupError):
            backup.decrypt_file(self.tmp / "trunc.kdabak", self.tmp / "x.bin", PASS)

    def test_create_verify_mirror_tamper_and_restore(self):
        rec = backup.create_backup(kind="MANUAL", user=self.admin)
        rec.refresh_from_db()
        self.assertEqual(rec.status, "OK")
        self.assertTrue(rec.verified)
        self.assertTrue(rec.mirrored)
        self.assertTrue((self.tmp / "mirror" / rec.filename).exists())
        path = self.tmp / "primary" / rec.filename
        self.assertNotIn(b"Test Member One", path.read_bytes())          # encrypted at rest

        # restore into a scratch database and check the data is there
        db = settings.DATABASES["default"]
        target = f"kda_restore_test_{uuid.uuid4().hex[:8]}"
        admin_conn = psycopg2.connect(dbname="postgres", user=db["USER"], password=db["PASSWORD"], host=db["HOST"] or None,
                                      port=db["PORT"] or None)
        admin_conn.autocommit = True
        try:
            admin_conn.cursor().execute(f'CREATE DATABASE "{target}"')
            manifest = backup.restore_backup(path, PASS, target_db=target, restore_media=False)
            self.assertEqual(manifest["database"], db["NAME"])
            with psycopg2.connect(dbname=target, user=db["USER"], password=db["PASSWORD"], host=db["HOST"] or None,
                                  port=db["PORT"] or None) as c2:
                cur = c2.cursor()
                cur.execute(f"SELECT full_name FROM {Member._meta.db_table} WHERE member_id=%s", [self.member.member_id])
                self.assertEqual(cur.fetchone()[0], "Test Member One")
                cur.execute(f"SELECT count(*) FROM {Due._meta.db_table}")
                self.assertEqual(cur.fetchone()[0], Due.objects.count())
            c2.close()
        finally:
            admin_conn.cursor().execute(f'DROP DATABASE IF EXISTS "{target}" WITH (FORCE)')
            admin_conn.close()

        # tampering is detected by verification
        data = bytearray(path.read_bytes())
        data[len(data) // 2] ^= 0xFF
        path.write_bytes(bytes(data))
        with self.assertRaises(backup.BackupError):
            backup.verify_backup(BackupRecord.objects.get(pk=rec.pk))

    def test_backup_refuses_without_passphrase(self):
        with override_settings(BACKUP_PASSPHRASE=""):
            with self.assertRaises(backup.BackupError):
                backup.create_backup()


class TwoDeviceConsistencyTests(Fixtures, TransactionTestCase):
    """Simulates the two authorised office computers using the system at the same time."""

    def setUp(self):
        self.build_fixtures()
        self.device_a = Client(REMOTE_ADDR="192.168.10.11")
        self.device_b = Client(REMOTE_ADDR="192.168.10.12")
        self.device_a.login(username="accounts", password=PASSWORD)
        self.device_b.login(username="manager", password=PASSWORD)

    def test_change_on_one_device_is_visible_on_the_other(self):
        due = Due.objects.get(member=self.member, category__code="MEMBERSHIP")
        r = self.device_a.post(reverse("finance:payment_create"), {
            "member": self.member.member_id, "due": due.pk, "category": due.category.pk, "method": self.cash.pk,
            "amount": "12000", "payment_date": due.due_date.isoformat(), "finalize": "on", "idempotency_key": uuid.uuid4().hex})
        self.assertEqual(r.status_code, 302)
        receipt = Payment.objects.get(member=self.member).receipt_number
        r = self.device_b.get(reverse("finance:payment_list"), {"q": receipt})
        self.assertContains(r, receipt)

    def test_concurrent_payments_cannot_overpay_a_due(self):
        due = Due.objects.get(member=self.member, category__code="MEMBERSHIP")     # 12,000 balance

        def pay(user):
            p, _ = fsvc.record_payment(member=self.member, amount=Decimal("8000"), category=due.category, method=self.cash,
                                       user=user, idempotency_key=uuid.uuid4().hex, due=due, finalize=True)
            return p.pk

        results = run_parallel(pay, [(self.accounts,), (self.manager,)])
        self.assertEqual(sorted(r[0] for r in results), ["ok", "rejected"])
        due.refresh_from_db()
        self.assertEqual(due.paid_amount, Decimal("8000"))

    def test_same_submission_from_two_devices_is_recorded_once(self):
        due = Due.objects.get(member=self.member, category__code="MEMBERSHIP")
        k = uuid.uuid4().hex

        def pay(user):
            p, _ = fsvc.record_payment(member=self.member, amount=Decimal("1000"), category=due.category, method=self.cash,
                                       user=user, idempotency_key=k, due=due)
            return p.pk

        results = run_parallel(pay, [(self.accounts,), (self.manager,)])
        self.assertEqual(len({r[1] for r in results}), 1)
        self.assertEqual(Payment.objects.filter(idempotency_key=k).count(), 1)

    def test_reference_numbers_unique_under_concurrency(self):
        from django.db import transaction

        def ref(_):
            with transaction.atomic():
                return yearly_reference("TST")

        results = run_parallel(ref, [(i,) for i in range(8)])
        refs = [r[1] for r in results]
        self.assertEqual(len(refs), 8)
        self.assertEqual(len(set(refs)), 8)
        nums = sorted(int(r.rsplit("-", 1)[1]) for r in refs)
        self.assertEqual(nums, list(range(nums[0], nums[0] + 8)))        # gap-free
