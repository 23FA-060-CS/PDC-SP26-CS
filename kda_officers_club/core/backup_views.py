from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from audit import services as audit

from .backup import BackupError, apply_retention, backup_dir, create_backup, verify_backup
from .models import BackupRecord
from .permissions import require_cap


@require_cap("manage_backups")
def backup_list(request):
    from django.conf import settings
    recs = BackupRecord.objects.select_related("created_by")[:100]
    usage = sum(r.size_bytes for r in BackupRecord.objects.filter(deleted_at__isnull=True))
    return render(request, "core/backups.html", {"records": recs, "usage": usage, "backup_dir": backup_dir(),
                                                 "mirror": settings.BACKUP_MIRROR_DIR,
                                                 "passphrase_set": bool(settings.BACKUP_PASSPHRASE)})


@require_cap("manage_backups")
@require_POST
def backup_create(request):
    try:
        rec = create_backup("MANUAL", request.user)
        apply_retention()
        audit.log("BACKUP_CREATED", obj=rec, changes={"file": rec.filename, "verified": rec.verified})
        if rec.verified:
            messages.success(request, f"Backup {rec.filename} created, encrypted and verified.")
        else:
            messages.warning(request, f"Backup created but verification failed: {rec.notes}")
    except BackupError as e:
        audit.log("BACKUP_FAILED", message=str(e))
        messages.error(request, f"Backup failed: {e}")
    return redirect("core:backups")


@require_cap("manage_backups")
@require_POST
def backup_verify(request, pk):
    rec = get_object_or_404(BackupRecord, pk=pk, deleted_at__isnull=True)
    try:
        verify_backup(rec)
        messages.success(request, f"{rec.filename} verified successfully.")
    except BackupError as e:
        rec.status = "VERIFY_FAILED"
        rec.verified = False
        rec.notes = str(e)
        rec.save(update_fields=["status", "verified", "notes"])
        messages.error(request, f"Verification failed: {e}")
    audit.log("BACKUP_VERIFIED", obj=rec, changes={"result": rec.status})
    return redirect("core:backups")
