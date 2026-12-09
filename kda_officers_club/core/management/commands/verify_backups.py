from django.core.management.base import BaseCommand

from core.backup import BackupError, verify_backup
from core.models import BackupRecord


class Command(BaseCommand):
    help = "Re-verify all retained backups (checksum, decryption, archive and dump readability)."

    def handle(self, *args, **o):
        bad = 0
        for rec in BackupRecord.objects.filter(deleted_at__isnull=True):
            try:
                verify_backup(rec)
                self.stdout.write(f"OK   {rec.filename}")
            except BackupError as e:
                bad += 1
                rec.status, rec.verified, rec.notes = "VERIFY_FAILED", False, str(e)
                rec.save(update_fields=["status", "verified", "notes"])
                self.stdout.write(self.style.ERROR(f"FAIL {rec.filename}: {e}"))
        if bad:
            raise SystemExit(1)
