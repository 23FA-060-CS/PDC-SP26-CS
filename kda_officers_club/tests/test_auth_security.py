from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import LoginHistory
from audit.models import AuditLog
from core.utils import ip_allowed, mask_cnic

from .base import PASSWORD, Fixtures


class LoginTests(Fixtures, TestCase):
    def setUp(self):
        self.build_fixtures()

    def test_unauthenticated_redirects_to_login(self):
        r = self.client.get(reverse("core:dashboard"))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("accounts:login"), r["Location"])

    def test_successful_login_records_history_and_audit(self):
        r = self.client.post(reverse("accounts:login"), {"username": "admin", "password": PASSWORD})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(LoginHistory.objects.filter(username_attempted="admin", success=True).exists())
        self.assertTrue(AuditLog.objects.filter(action="LOGIN").exists())
        self.assertEqual(self.client.get(reverse("core:dashboard")).status_code, 200)

    def test_wrong_password_rejected(self):
        r = self.client.post(reverse("accounts:login"), {"username": "admin", "password": "wrong"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(LoginHistory.objects.filter(username_attempted="admin", success=False).exists())
        self.assertEqual(self.client.get(reverse("core:dashboard")).status_code, 302)

    @override_settings(LOGIN_MAX_FAILED_ATTEMPTS=3)
    def test_rate_limit_locks_account_even_with_correct_password(self):
        for _ in range(3):
            self.client.post(reverse("accounts:login"), {"username": "admin", "password": "bad"})
        r = self.client.post(reverse("accounts:login"), {"username": "admin", "password": PASSWORD})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Too many")
        self.assertEqual(self.client.get(reverse("core:dashboard")).status_code, 302)

    def test_inactive_user_cannot_login(self):
        self.reception.is_active = False
        self.reception.save()
        self.client.post(reverse("accounts:login"), {"username": "reception", "password": PASSWORD})
        self.assertEqual(self.client.get(reverse("core:dashboard")).status_code, 302)

    def test_logout_requires_post(self):
        self.client.login(username="admin", password=PASSWORD)
        self.assertEqual(self.client.get(reverse("accounts:logout")).status_code, 405)
        self.client.post(reverse("accounts:logout"))
        self.assertEqual(self.client.get(reverse("core:dashboard")).status_code, 302)

    def test_forced_password_change(self):
        self.reception.must_change_password = True
        self.reception.save()
        self.client.login(username="reception", password=PASSWORD)
        r = self.client.get(reverse("core:dashboard"))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("accounts:password_change"), r["Location"])

    def test_passwords_are_hashed(self):
        self.admin.refresh_from_db()
        self.assertNotIn(PASSWORD, self.admin.password)
        self.assertTrue(self.admin.password.startswith(("pbkdf2", "argon2", "scrypt")))


class NetworkAndMaskingTests(TestCase):
    def test_ip_allowlist(self):
        with self.settings(ALLOWED_CLIENT_NETWORKS=["192.168.1.0/24"]):
            self.assertTrue(ip_allowed("192.168.1.20"))
            self.assertFalse(ip_allowed("10.0.0.5"))
            self.assertTrue(ip_allowed("127.0.0.1"))  # the server itself
        with self.settings(ALLOWED_CLIENT_NETWORKS=[]):
            self.assertTrue(ip_allowed("10.0.0.5"))  # empty list = no restriction

    @override_settings(ALLOWED_CLIENT_NETWORKS=["192.168.50.0/24"])
    def test_middleware_blocks_unknown_device(self):
        r = self.client.get(reverse("accounts:login"), REMOTE_ADDR="10.9.9.9")
        self.assertEqual(r.status_code, 403)
        r = self.client.get(reverse("accounts:login"), REMOTE_ADDR="192.168.50.7")
        self.assertEqual(r.status_code, 200)

    def test_cnic_mask(self):
        masked = mask_cnic("42101-1234567-1")
        self.assertNotIn("1234567", masked)
        self.assertTrue(masked.endswith("1"))


class ProxyHeaderTests(TestCase):
    def test_forwarded_header_trusted_only_from_proxy(self):
        from django.test import RequestFactory
        from core.utils import client_ip
        rf = RequestFactory()
        with self.settings(TRUSTED_PROXIES=["172.16.0.0/12", "127.0.0.1"]):
            req = rf.get("/", REMOTE_ADDR="172.18.0.5", HTTP_X_REAL_IP="192.168.1.21")
            self.assertEqual(client_ip(req), "192.168.1.21")
            spoof = rf.get("/", REMOTE_ADDR="192.168.1.99", HTTP_X_REAL_IP="192.168.1.21")
            self.assertEqual(client_ip(spoof), "192.168.1.99")
