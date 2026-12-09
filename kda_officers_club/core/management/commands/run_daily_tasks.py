from django.core.management.base import BaseCommand

from audit import services as audit
from core.backup import BackupError, apply_retention, create_backup
from notifications.services import refresh_system_notifications


class Command(BaseCommand):
    help = "Daily maintenance: automated encrypted backup, retention policy, and alert generation. Schedule via cron/systemd timer."

    def add_arguments(self, parser):
        parser.add_argument("--skip-backup", action="store_true")

    def handle(self, *args, **opts):
        n = refresh_system_notifications(force=True)
        self.stdout.write(f"Notifications generated: {n}")
        if not opts["skip_backup"]:
            try:
                rec = create_backup("AUTO")
                removed = apply_retention()
                audit.log("BACKUP_CREATED", obj=rec, message="Automated daily backup",
                          changes={"verified": rec.verified, "mirrored": rec.mirrored, "retention_removed": removed})
                self.stdout.write(self.style.SUCCESS(f"Backup {rec.filename} verified={rec.verified} mirrored={rec.mirrored}; removed {removed} old"))
            except BackupError as e:
                audit.log("BACKUP_FAILED", message=f"Automated backup failed: {e}")
                from notifications.services import notify
                notify("Automated backup FAILED", str(e), level="danger", category="SYSTEM", audience_cap="manage_backups")
                self.stderr.write(self.style.ERROR(f"Backup failed: {e}"))
                raise SystemExit(1)
