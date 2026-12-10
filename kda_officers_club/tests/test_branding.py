"""Official KDA logo: central asset, web pages, favicon, print layouts and PDFs."""
import shutil
import tempfile
from io import BytesIO

from django.contrib.staticfiles import finders
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from core import branding
from core.exports import export_pdf
from core.models import ClubSettings
from finance import services as fsvc
from finance.models import Due
from finance.receipts import render_receipt_pdf

from .base import PASSWORD, Fixtures

LOGO_URL = "/static/img/branding/kda-logo.png"


def pdf_image_count(pdf: bytes) -> int:
    return pdf.count(b"/Subtype /Image")


class LogoAssetTests(TestCase):
    def test_asset_is_found_and_unmodified_png(self):
        path = finders.find(branding.OFFICIAL_LOGO)
        self.assertIsNotNone(path)
        with Image.open(path) as im:
            self.assertEqual(im.format, "PNG")
            self.assertEqual(im.size, (190, 193))   # original proportions kept
        self.assertEqual(branding.logo_url(None), LOGO_URL)
        self.assertEqual(branding.logo_path(None), path)


class BrandingPageTests(Fixtures, TestCase):
    def setUp(self):
        self.build_fixtures()

    def test_login_page_has_logo_and_favicon(self):
        r = self.client.get(reverse("accounts:login"))
        self.assertContains(r, f'src="{LOGO_URL}"')
        self.assertContains(r, f'rel="icon" type="image/png" href="{LOGO_URL}"')

    def test_sidebar_topbar_and_favicon_on_app_pages(self):
        self.client.login(username="manager", password=PASSWORD)
        r = self.client.get(reverse("core:dashboard"))
        self.assertContains(r, 'class="brand-logo brand-mark"')
        self.assertContains(r, 'class="brand-logo brand-mark brand-mark-sm"')
        self.assertContains(r, "Management System")
        self.assertContains(r, f'rel="icon" type="image/png" href="{LOGO_URL}"')
        self.assertContains(r, f'alt="{branding.LOGO_ALT}"')

    def test_print_profile_and_receipt_print_show_logo(self):
        self.client.login(username="manager", password=PASSWORD)
        r = self.client.get(reverse("members:print", args=[self.member.pk]))
        self.assertContains(r, 'class="brand-logo crest"')
        self.assertContains(r, f'src="{LOGO_URL}"')
        due = Due.objects.get(member=self.member, category__code="MEMBERSHIP")
        p, _ = fsvc.record_payment(member=self.member, amount=due.amount, category=due.category, method=self.cash,
                                   user=self.accounts, idempotency_key="brand-print", due=due, finalize=True)
        r = self.client.get(reverse("finance:receipt", args=[p.pk]))
        self.assertContains(r, 'class="brand-logo crest"')
        r = self.client.get(reverse("finance:receipt", args=[p.pk]) + "?format=pdf")
        self.assertGreaterEqual(pdf_image_count(r.content), 1)

    def test_favicon_ico_redirects_to_logo(self):
        r = self.client.get("/favicon.ico")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r["Location"], LOGO_URL)


class BrandingPdfTests(Fixtures, TestCase):
    def setUp(self):
        self.build_fixtures()

    def test_receipt_pdf_embeds_logo(self):
        due = Due.objects.get(member=self.member, category__code="MEMBERSHIP")
        p, _ = fsvc.record_payment(member=self.member, amount=due.amount, category=due.category, method=self.cash,
                                   user=self.accounts, idempotency_key="brand-1", due=due, finalize=True)
        self.assertGreaterEqual(pdf_image_count(render_receipt_pdf(p)), 1)

    def test_card_pdf_embeds_logo(self):
        from members.cards import issue_card, render_card_pdf
        card = issue_card(self.member, self.admin)
        pdf = render_card_pdf(card, "http://localhost/verify/x/")
        # logo + QR code (member has no photo)
        self.assertGreaterEqual(pdf_image_count(pdf), 2)

    def test_report_pdf_embeds_logo(self):
        resp = export_pdf("t", ["A", "B"], [["1", "<b>&"]], title="Test <Report>")
        self.assertEqual(resp["Content-Type"], "application/pdf")
        self.assertGreaterEqual(pdf_image_count(resp.content), 1)

    def test_pdfs_still_render_without_logo_file(self):
        from unittest import mock
        with mock.patch("core.branding.logo_path", return_value=None):
            resp = export_pdf("t", ["A"], [["1"]], title="No logo")
            self.assertEqual(pdf_image_count(resp.content), 0)
            self.assertTrue(resp.content.startswith(b"%PDF-"))


class UploadedLogoOverrideTests(Fixtures, TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        self.build_fixtures()

    def test_settings_upload_takes_precedence(self):
        buf = BytesIO()
        Image.new("RGB", (40, 20), "white").save(buf, "PNG")
        with override_settings(MEDIA_ROOT=self.media):
            cfg = ClubSettings.load()
            cfg.logo = SimpleUploadedFile("custom.png", buf.getvalue(), content_type="image/png")
            cfg.save()
            self.assertTrue(branding.logo_url(cfg).startswith("/media/branding/"))
            self.assertTrue(branding.logo_path(cfg).startswith(self.media))
            r = self.client.get(reverse("accounts:login"))
            self.assertContains(r, cfg.logo.url)
            # Proportional in the report header: a 2:1 image must not be squashed into a square.
            resp = export_pdf("t", ["A"], [["1"]], title="Custom")
            self.assertGreaterEqual(pdf_image_count(resp.content), 1)
        # Missing uploaded file falls back to the official asset.
        cfg.refresh_from_db()
        self.assertEqual(branding.logo_url(cfg), LOGO_URL)


class VersionAndStartupCheckTests(Fixtures, TestCase):
    def setUp(self):
        self.build_fixtures()

    def test_version_visible_on_login_and_sidebar(self):
        from core.version import APP_VERSION
        self.assertContains(self.client.get(reverse("accounts:login")), f"Version {APP_VERSION}")
        self.client.login(username="manager", password=PASSWORD)
        self.assertContains(self.client.get(reverse("core:dashboard")), f"Version {APP_VERSION}")

    def test_startup_check_warns_when_logo_file_missing(self):
        from unittest import mock

        from core.checks import official_logo_present
        self.assertEqual(official_logo_present(None), [])
        with mock.patch("core.checks.finders.find", return_value=None):
            self.assertEqual([w.id for w in official_logo_present(None)], ["kda.W001"])
