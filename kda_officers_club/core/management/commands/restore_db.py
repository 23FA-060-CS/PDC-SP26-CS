import getpass
import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core.backup import BackupError, restore_backup


class Command(BaseCommand):
    help = ("Restore a .kdabak backup. DESTRUCTIVE: replaces the target database contents. "
            "Stop the application (gunicorn) before restoring the live database.")

    def add_arguments(self, parser):
        parser.add_argument("file")
        parser.add_argument("--target-db", help="Restore into another (existing, empty) database, e.g. for a restore test.")
        parser.add_argument("--no-media", action="store_true")
        parser.add_argument("--yes", action="store_true", help="Do not ask for confirmation.")

    def handle(self, *args, **o):
        if not os.path.exists(o["file"]):
            raise CommandError("Backup file not found.")
        target = o["target_db"] or settings.DATABASES["default"]["NAME"]
        if not o["yes"]:
            ans = input(f"This will REPLACE all data in database '{target}'. Type the database name to continue: ")
            if ans.strip() != target:
                raise CommandError("Aborted.")
        passphrase = settings.BACKUP_PASSPHRASE or getpass.getpass("Backup passphrase: ")
        try:
            manifest = restore_backup(o["file"], passphrase, target_db=o["target_db"], restore_media=not o["no_media"])
        except BackupError as e:
            raise CommandError(str(e))
        self.stdout.write(self.style.SUCCESS(f"Restored backup created {manifest['created_at']} into '{target}'."))
