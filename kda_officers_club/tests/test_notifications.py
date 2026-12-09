from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from members.models import Member
from notifications import services as nsvc
from notifications.models import Notification

from .base import PASSWORD, Fixtures


class NotificationTests(Fixtures, TestCase):
    def setUp(self):
        self.build_fixtures()

    def test_expiry_alerts_are_bucketed_deduplicated_and_targeted(self):
        Member.objects.filter(pk=self.member.pk).update(membership_expiry=timezone.localdate() + timedelta(days=6))
        nsvc.refresh_system_notifications(force=True)
        n = Notification.objects.get(category="RENEWAL")
        self.assertIn("Bucket: 7 days", n.message)
        self.assertEqual(n.level, "danger")
        nsvc.refresh_system_notifications(force=True)                   # running twice creates no duplicates
        self.assertEqual(Notification.objects.filter(category="RENEWAL").count(), 1)
        self.assertIn(n, nsvc.visible_for(self.membership_officer))     # has manage_memberships
        self.assertNotIn(n, nsvc.visible_for(self.reception))
        # stored status is never changed automatically
        self.member.refresh_from_db()
        self.assertEqual(self.member.status, Member.ACTIVE)

    def test_unread_count_and_mark_read(self):
        Member.objects.filter(pk=self.member.pk).update(membership_expiry=timezone.localdate() + timedelta(days=20))
        nsvc.refresh_system_notifications(force=True)
        self.assertGreaterEqual(nsvc.unread_count_for(self.manager), 1)
        nsvc.mark_read(self.manager, nsvc.visible_for(self.manager))
        self.assertEqual(nsvc.unread_count_for(self.manager), 0)
        self.client.login(username="manager", password=PASSWORD)
        self.assertEqual(self.client.get(reverse("notifications:list")).status_code, 200)

    def test_daily_task_command(self):
        from io import StringIO
        from django.core.management import call_command
        Member.objects.filter(pk=self.member.pk).update(membership_expiry=timezone.localdate() + timedelta(days=3))
        call_command("run_daily_tasks", "--skip-backup", stdout=StringIO())
        self.assertTrue(Notification.objects.filter(category="RENEWAL").exists())
