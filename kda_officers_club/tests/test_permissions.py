from django.test import TestCase
from django.urls import reverse

from .base import PASSWORD, Fixtures

# (url name, kwargs) -> roles that MUST get 200; every other role must get 403
MATRIX = [
    ("finance:payment_list", {}, {"admin", "manager", "accounts", "membership", "bookings"}),
    ("finance:payment_create", {}, {"admin", "manager", "accounts", "membership", "bookings"}),
    ("bookings:create", {}, {"admin", "manager", "bookings"}),
    ("reports:index", {}, {"admin", "manager", "accounts", "membership", "bookings", "reception"}),  # reception: visitor reports
    ("reports:run", {"slug": "daily-collections"}, {"admin", "manager", "accounts"}),
    ("accounts:staff_list", {}, {"admin"}),
    ("audit:list", {}, {"admin", "manager"}),
    ("members:create", {}, {"admin", "manager", "membership"}),
    ("core:backups", {}, {"admin"}),
    ("visitors:create", {}, {"admin", "manager", "reception"}),
]


class PermissionMatrixTests(Fixtures, TestCase):
    def setUp(self):
        self.build_fixtures()

    def test_server_side_enforcement(self):
        for user in (self.admin, self.manager, self.membership_officer, self.accounts, self.booking_officer, self.reception):
            self.client.login(username=user.username, password=PASSWORD)
            for name, kw, allowed in MATRIX:
                url = reverse(name, kwargs=kw)
                code = self.client.get(url).status_code
                if user.username in allowed:
                    self.assertEqual(code, 200, f"{user.username} should access {url}")
                else:
                    self.assertEqual(code, 403, f"{user.username} should be denied {url}, got {code}")
            self.client.logout()

    def test_reception_cannot_finalise_or_reverse(self):
        from finance import services as fsvc
        from django.core.exceptions import ValidationError
        import uuid
        with self.assertRaises(ValidationError):
            fsvc.record_payment(member=self.member, amount=100, category=self.member.dues.first().category, method=self.cash,
                                user=self.reception, idempotency_key=uuid.uuid4().hex, finalize=True)

    def test_post_actions_blocked_for_unauthorised_role(self):
        self.client.login(username="reception", password=PASSWORD)
        r = self.client.post(reverse("members:archive", args=[self.member.pk]), {"reason": "x"})
        self.assertEqual(r.status_code, 403)
        self.member.refresh_from_db()
        self.assertFalse(self.member.is_archived)
