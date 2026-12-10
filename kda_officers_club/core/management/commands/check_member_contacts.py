"""Read-only report of member records whose CNIC or phone numbers break the strict rules.

Records saved before the strict validation existed (or while it could be bypassed) are listed so staff can
correct them through Edit Member. Nothing is changed by this command."""
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand

from core.validators import clean_cnic_strict, clean_pk_mobile
from members.models import Member

CHECKS = [("cnic", "CNIC", clean_cnic_strict), ("mobile", "Mobile", lambda v: clean_pk_mobile(v, required=True)),
          ("alt_mobile", "Alternative contact", clean_pk_mobile),
          ("emergency_contact_phone", "Emergency contact phone", clean_pk_mobile)]


class Command(BaseCommand):
    help = "List members whose CNIC, mobile, alternative or emergency number is invalid (read-only)."

    def handle(self, *args, **opts):
        bad = 0
        for m in Member.objects.order_by("member_id").iterator():
            problems = []
            for field, label, check in CHECKS:
                value = getattr(m, field)
                try:
                    if check(value) != (value or "").strip():
                        problems.append(f"{label} {value!r}: not in the standard format")
                except ValidationError as e:
                    problems.append(f"{label} {value!r}: {e.messages[0]}")
            if problems:
                bad += 1
                self.stdout.write(f"{m.member_id}  {m.full_name}")
                for p in problems:
                    self.stdout.write(f"    - {p}")
        total = Member.objects.count()
        if bad:
            self.stdout.write(self.style.WARNING(
                f"{bad} of {total} member records need correcting (open each one and use Edit Member)."))
        else:
            self.stdout.write(self.style.SUCCESS(f"All {total} member records have valid CNIC and phone numbers."))
