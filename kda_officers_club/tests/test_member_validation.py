"""Strict field-level validation of the Add Member and Edit Member forms."""
from datetime import timedelta
from unittest import mock

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import ClubSettings
from core.validators import clean_cnic_strict, clean_person_name, clean_pk_mobile
from members.forms import MemberForm
from members.models import Member

from .base import PASSWORD, Fixtures

VALID_CNICS = [("4210112345671", "42101-1234567-1"), ("42101-1234567-1", "42101-1234567-1"),
               ("  35202-7654321-9 ", "35202-7654321-9")]
INVALID_CNICS = ["42101-123456A-1", "4210112345", "42101123456712", "42101 1234567 1", "42101_1234567_1",
                 "4210-11234567-1", "42101-1234567-12", "ABCDE-FGHIJKL-M", "42101/1234567/1", "+421011234567"]
VALID_MOBILES = ["03001234567", "03451234567", " 03219876543 "]
INVALID_MOBILES = ["0300-1234567", "+923001234567", "923001234567", "3001234567", "030012345678", "0300123456",
                   "04001234567", "0300 1234567", "0300abc4567", "(0300)1234567", "021345678901"]
VALID_NAMES = ["Muhammad Ali Khan", "Abdul-Rehman", "D'Souza", "Syed  Hasan   Raza", "Zoë Ahmed", "محمد علی"]
INVALID_NAMES = ["Ali123", "Ali Khan 2", "Ali@Khan", "Dr. Ali", "Ali_Khan", "-Ali", "Ali-", "'Ali", "A",
                 "<script>", "Ali Khan!", "Ali, Khan", "12345"]


class ValidatorUnitTests(TestCase):
    def test_cnic(self):
        for raw, expected in VALID_CNICS:
            self.assertEqual(clean_cnic_strict(raw), expected, raw)
        self.assertEqual(clean_cnic_strict(""), "")
        for raw in INVALID_CNICS:
            with self.assertRaises(ValidationError, msg=raw):
                clean_cnic_strict(raw)

    def test_mobile(self):
        for raw in VALID_MOBILES:
            self.assertEqual(clean_pk_mobile(raw), raw.strip())
        self.assertEqual(clean_pk_mobile(""), "")
        with self.assertRaises(ValidationError):
            clean_pk_mobile("", required=True)
        for raw in INVALID_MOBILES:
            with self.assertRaises(ValidationError, msg=raw):
                clean_pk_mobile(raw)

    def test_name(self):
        for raw in VALID_NAMES:
            self.assertEqual(clean_person_name(raw), " ".join(raw.split()))
        for raw in INVALID_NAMES:
            with self.assertRaises(ValidationError, msg=raw):
                clean_person_name(raw)


class MemberFormHelpers(Fixtures):
    def setUp(self):
        self.build_fixtures()
        self.client.login(username="manager", password=PASSWORD)
        self.today = timezone.localdate()

    # -- helpers -----------------------------------------------------------
    def create_data(self, **extra):
        data = {"full_name": "Valid Person", "cnic": "4210133333333", "mobile": "03003333333", "gender": "M",
                "category": self.category.pk, "plan": self.plan.pk, "registration_date": self.today.isoformat(),
                "charge_fees": "on"}
        data.update(extra)
        return data

    def edit_data(self, member, **extra):
        form = MemberForm(instance=member, user=self.manager)
        data = {}
        for name, field in form.fields.items():
            if name == "photo" or field.disabled:
                continue
            v = form.initial.get(name)
            if v is None:
                continue
            data[name] = v.pk if hasattr(v, "pk") else (v.isoformat() if hasattr(v, "isoformat") else v)
        data.update(extra)
        return data

    def create(self, **extra):
        return self.client.post(reverse("members:create"), self.create_data(**extra))

    def edit(self, member=None, **extra):
        member = member or self.member
        return self.client.post(reverse("members:edit", args=[member.pk]), self.edit_data(member, **extra))

    def assertFieldError(self, response, field):
        self.assertEqual(response.status_code, 200, "form should be redisplayed, not saved")
        form = response.context["form"]
        self.assertIn(field, form.errors, f"expected an error on {field}, got {dict(form.errors)}")
        # invalid input is highlighted
        self.assertIn("is-invalid", form.fields[field].widget.attrs.get("class", ""))
        self.assertContains(response, 'aria-invalid="true"')



class MemberFormValidationTests(MemberFormHelpers, TestCase):
    # -- Add Member --------------------------------------------------------
    def test_valid_registration_saves_formatted_values(self):
        r = self.create(full_name="  Abdul-Rehman   D'Souza ", alt_mobile="03214444444",
                        emergency_contact_phone="03335555555", email="abdul@example.com")
        self.assertEqual(r.status_code, 302)
        m = Member.objects.get(cnic="42101-3333333-3")
        self.assertEqual(m.full_name, "Abdul-Rehman D'Souza")
        self.assertEqual((m.mobile, m.alt_mobile, m.emergency_contact_phone), ("03003333333", "03214444444", "03335555555"))

    def test_optional_fields_may_be_blank(self):
        r = self.create(cnic="", alt_mobile="", emergency_contact_phone="", email="")
        self.assertEqual(r.status_code, 302)

    def test_invalid_cnic_values_rejected_on_create(self):
        for bad in INVALID_CNICS:
            self.assertFieldError(self.create(cnic=bad), "cnic")
        self.assertFalse(Member.objects.filter(full_name="Valid Person").exists())

    def test_database_constraint_message_is_shown_beside_cnic(self):
        # If the form-level check is bypassed, Django's model constraint check still catches it
        with mock.patch.object(MemberForm, "clean_cnic", lambda form: "42101-1111111-1"):
            r = self.create()
        self.assertFieldError(r, "cnic")
        self.assertNotIn("__all__", r.context["form"].errors)
        self.assertContains(r, "already registered")

    def test_duplicate_cnic_rejected_in_any_format(self):
        for dup in ("42101-1111111-1", "4210111111111"):
            r = self.create(cnic=dup)
            self.assertFieldError(r, "cnic")
            self.assertContains(r, "already registered")

    def test_invalid_mobile_rejected(self):
        for bad in INVALID_MOBILES:
            self.assertFieldError(self.create(mobile=bad), "mobile")
        self.assertFieldError(self.create(mobile=""), "mobile")      # required

    def test_invalid_alternative_and_emergency_numbers_rejected(self):
        for bad in ("0300-1234567", "+923001234567", "12345", "0300abcdefg"):
            self.assertFieldError(self.create(alt_mobile=bad), "alt_mobile")
            self.assertFieldError(self.create(emergency_contact_phone=bad), "emergency_contact_phone")

    def test_invalid_email_rejected(self):
        for bad in ("not-an-email", "ali@", "@example.com", "ali@@example.com", "ali example@x.com"):
            self.assertFieldError(self.create(email=bad), "email")

    def test_invalid_full_name_rejected(self):
        for bad in INVALID_NAMES:
            self.assertFieldError(self.create(full_name=bad), "full_name")

    def test_future_date_of_birth_rejected(self):
        self.assertFieldError(self.create(date_of_birth=(self.today + timedelta(days=1)).isoformat()), "date_of_birth")
        r = self.create(date_of_birth=self.today.isoformat())
        self.assertEqual(r.status_code, 302)

    def test_future_registration_date_needs_authorised_exception(self):
        future = (self.today + timedelta(days=3)).isoformat()
        self.assertFieldError(self.create(registration_date=future), "registration_date")
        cfg = ClubSettings.load()
        cfg.allow_future_registration_date = True
        cfg.save()
        r = self.create(registration_date=future)
        self.assertEqual(r.status_code, 302)

    def test_several_errors_reported_together(self):
        r = self.create(full_name="Ali1", cnic="123", mobile="12", email="x")
        self.assertEqual(set(r.context["form"].errors), {"full_name", "cnic", "mobile", "email"})

    def test_form_shows_examples_and_client_side_hooks(self):
        r = self.client.get(reverse("members:create"))
        for snippet in ('placeholder="42101-1234567-1"', 'placeholder="03001234567"', 'data-validate="cnic"',
                        'data-validate="mobile"', 'data-validate="name"', 'data-validate="email"',
                        f'max="{self.today.isoformat()}"', 'inputmode="numeric"'):
            self.assertContains(r, snippet)

    def test_concurrent_duplicate_cnic_is_a_form_error_not_a_crash(self):
        # Simulate another device saving the same CNIC after this form was validated:
        # skip both the form check and the model constraint check so the database itself refuses.
        with mock.patch.object(MemberForm, "clean_cnic", lambda form: "42101-1111111-1"), \
                mock.patch.object(Member, "validate_constraints", lambda self, exclude=None: None):
            r = self.create()
        self.assertFieldError(r, "cnic")
        self.assertContains(r, "just registered from another device")
        self.assertEqual(Member.objects.filter(cnic="42101-1111111-1").count(), 1)

    # -- Edit Member -------------------------------------------------------
    def test_edit_unchanged_existing_record_still_saves(self):
        r = self.edit()
        self.assertEqual(r.status_code, 302)

    def test_edit_applies_same_rules(self):
        self.assertFieldError(self.edit(cnic="42101-12345AB-1"), "cnic")
        self.assertFieldError(self.edit(mobile="0300-1111111"), "mobile")
        self.assertFieldError(self.edit(alt_mobile="+923001111111"), "alt_mobile")
        self.assertFieldError(self.edit(emergency_contact_phone="0300"), "emergency_contact_phone")
        self.assertFieldError(self.edit(email="bad@"), "email")
        self.assertFieldError(self.edit(full_name="Member 1"), "full_name")
        self.assertFieldError(self.edit(date_of_birth=(self.today + timedelta(days=1)).isoformat()), "date_of_birth")
        self.assertFieldError(self.edit(registration_date=(self.today + timedelta(days=1)).isoformat()),
                              "registration_date")
        self.member.refresh_from_db()
        self.assertEqual(self.member.mobile, "03001111111")       # nothing was saved

    def test_edit_cannot_take_another_members_cnic_but_may_keep_its_own(self):
        other = self.make_member("Other Member", cnic="42101-2222222-2", mobile="03002222222")
        self.assertFieldError(self.edit(other, cnic="4210111111111"), "cnic")
        r = self.edit(other, cnic="4210122222222", mobile="03009998887")
        self.assertEqual(r.status_code, 302)
        other.refresh_from_db()
        self.assertEqual((other.cnic, other.mobile), ("42101-2222222-2", "03009998887"))

    def test_restricted_role_edit_keeps_hidden_cnic(self):
        # A user who may edit members but not see CNIC numbers (no view_sensitive)
        from django.contrib.auth.models import Permission
        self.client.logout()
        self.reception.groups.clear()
        self.reception.user_permissions.set(Permission.objects.filter(
            content_type__app_label="core", codename__in=["view_members", "manage_members"]))
        self.client.login(username="reception", password=PASSWORD)
        r = self.client.post(reverse("members:edit", args=[self.member.pk]),
                             self.edit_data(self.member, designation="Director"))
        self.assertEqual(r.status_code, 302)
        self.member.refresh_from_db()
        self.assertEqual(self.member.cnic, "42101-1111111-1")

    def test_model_level_validation_matches_form(self):
        m = Member(member_id="X-1", full_name="Bad 1", cnic="4210111111", mobile="0300-1", category=self.category,
                   alt_mobile="+92300", emergency_contact_phone="abc")
        with self.assertRaises(ValidationError) as ctx:
            m.full_clean()
        self.assertTrue({"full_name", "cnic", "mobile", "alt_mobile", "emergency_contact_phone"}
                        <= set(ctx.exception.message_dict))

    def test_existing_demo_style_records_remain_valid(self):
        for m in Member.objects.all():
            m.full_clean()   # would raise if any stored record broke the new rules


class PhoneLengthRegressionTests(MemberFormHelpers, TestCase):
    """Regression: over-long numbers were silently truncated by the browser (HTML maxlength) into a different,
    valid-looking number and saved. They must now reach the server untouched and be rejected."""
    TOO_LONG = ["030012345678", "0300123456789", "03001234567890123456", "030012345678901234567890"]
    TOO_SHORT = ["0300123456", "030012345", "0300", "03"]
    NON_ASCII = ["03٠٠١٢٣٤٥٦٧", "０３００１２３４５６７", "03۰۰۱۲۳۴۵۶۷"]
    PHONE_FIELDS = ["mobile", "alt_mobile", "emergency_contact_phone"]

    def test_inputs_have_no_truncating_maxlength(self):
        for form in (MemberForm(user=self.manager), MemberForm(instance=self.member, user=self.manager)):
            for name in self.PHONE_FIELDS + ["cnic"]:
                self.assertNotIn("maxlength", form.fields[name].widget.attrs, name)
        import re
        html = self.client.get(reverse("members:create")).content.decode()
        for name in self.PHONE_FIELDS + ["cnic"]:
            tag = re.search(rf'<input[^>]*name="{name}"[^>]*>', html).group(0)
            self.assertNotIn("maxlength", tag, name)

    def test_wrong_lengths_letters_and_non_ascii_rejected_on_add(self):
        count = Member.objects.count()
        for field in self.PHONE_FIELDS:
            for bad in self.TOO_LONG + self.TOO_SHORT + self.NON_ASCII + ["0300abcdefg", "abcdefghijk"]:
                r = self.create(**{field: bad})
                self.assertFieldError(r, field)
                self.assertContains(r, "digit")
        self.assertEqual(Member.objects.count(), count)

    def test_too_long_message_states_the_length(self):
        r = self.create(mobile="030012345678")
        self.assertContains(r, "Mobile number must be exactly 11 digits (you entered 12).")
        r = self.create(cnic="42101-1234567-12")
        self.assertContains(r, "CNIC must contain exactly 13 digits (you entered 14).")

    def test_wrong_lengths_rejected_on_edit_and_record_unchanged(self):
        self.member.alt_mobile = "03211111111"
        self.member.save()
        for field in self.PHONE_FIELDS:
            for bad in self.TOO_LONG + self.TOO_SHORT + self.NON_ASCII + ["0300abcdefg"]:
                self.assertFieldError(self.edit(**{field: bad}), field)
        self.member.refresh_from_db()
        self.assertEqual((self.member.mobile, self.member.alt_mobile, self.member.emergency_contact_phone),
                         ("03001111111", "03211111111", ""))
        # valid edit still saves; optional numbers can be cleared
        r = self.edit(mobile="03111234567", alt_mobile="", emergency_contact_phone="03451234567")
        self.assertEqual(r.status_code, 302)
        self.member.refresh_from_db()
        self.assertEqual((self.member.mobile, self.member.alt_mobile, self.member.emergency_contact_phone),
                         ("03111234567", "", "03451234567"))

    def test_extra_cnic_digit_rejected_not_truncated(self):
        self.assertFieldError(self.create(cnic="42101-1234567-12"), "cnic")
        self.assertFieldError(self.create(cnic="42101123456712"), "cnic")
        self.assertFalse(Member.objects.filter(cnic="42101-1234567-1").exists())

    def test_model_validators_reject_trailing_newline_and_non_ascii(self):
        for bad in ("03001234567\n", "03٠٠١٢٣٤٥٦٧"):
            m = Member(full_name="Model Check", mobile=bad, category=self.category)
            with self.assertRaises(ValidationError):
                m.full_clean(exclude=["member_id", "registration_date"])


class ImportAndToolingPhoneTests(Fixtures, TestCase):
    def setUp(self):
        self.build_fixtures()

    def test_import_applies_the_same_strict_rule(self):
        from imports.services import validate_row
        mapping = {"full_name": "Name", "mobile": "Mobile", "alt_mobile": "Alt", "emergency_contact_phone": "Emg",
                   "category": "Cat"}
        base = {"Name": "Import Person", "Mobile": "03001234567", "Alt": "", "Emg": "", "Cat": "Regular Member"}

        def errors(**over):
            return validate_row({**base, **over}, mapping, set())[1]
        self.assertFalse([e for e in errors() if "Mobile" in e or "Contact" in e])
        for col in ("Mobile", "Alt", "Emg"):
            for bad in ("030012345678", "0300123456", "0300-1234567", "+923001234567", "0300abcdefg"):
                self.assertTrue(any("11 digits" in e or "digits only" in e for e in errors(**{col: bad})), (col, bad))
        # Excel stores 03001234567 typed into a number cell as 3001234567: that lost zero is restored
        self.assertFalse([e for e in errors(Mobile=3001234567) if "Mobile" in e])
        self.assertFalse([e for e in errors(Mobile=3001234567.0) if "Mobile" in e])
        self.assertTrue([e for e in errors(Mobile=30012345678) if "Mobile" in e])     # 11-digit number: wrong

    def test_check_member_contacts_lists_invalid_records_without_changing_them(self):
        from io import StringIO

        from django.core.management import call_command
        Member.objects.filter(pk=self.member.pk).update(mobile="0300123456", alt_mobile="+923001234567")
        out = StringIO()
        call_command("check_member_contacts", stdout=out)
        text = out.getvalue()
        self.assertIn(self.member.member_id, text)
        self.assertIn("exactly 11 digits (you entered 10)", text)
        self.assertIn("1 of", text)
        self.member.refresh_from_db()
        self.assertEqual(self.member.mobile, "0300123456")            # read-only
