from django.core.management.base import BaseCommand, CommandError

from core.backup import BackupError, apply_retention, create_backup


class Command(BaseCommand):
    help = "Create an encrypted, verified backup of the database and media files."

    def add_arguments(self, parser):
        parser.add_argument("--kind", default="MANUAL", choices=["MANUAL", "AUTO"])
        parser.add_argument("--no-media", action="store_true")

    def handle(self, *args, **o):
        try:
            rec = create_backup(o["kind"], include_media=not o["no_media"])
        except BackupError as e:
            raise CommandError(str(e))
        apply_retention()
        self.stdout.write(self.style.SUCCESS(f"{rec.filename} size={rec.size_bytes} sha256={rec.sha256} verified={rec.verified}"))
