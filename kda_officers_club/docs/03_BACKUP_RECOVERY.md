# Backup & Recovery Guide

## What is backed up

Each backup is one encrypted file named `kda_cmis_YYYYmmdd_HHMMSS_<kind>.kdabak` containing:

* `db.dump`: a complete PostgreSQL dump (`pg_dump -Fc`) with all members, payments, bookings, history and audit log.
* `media/`: uploaded photos and documents.
* `manifest.json`: creation time, database name and the SHA-256 checksum of the dump.

**Encryption:** AES-256-GCM in authenticated 1 MiB chunks. The key is derived with scrypt from
`BACKUP_PASSPHRASE` and a random salt. A file that has been altered, truncated or decrypted with
the wrong passphrase is rejected.

> **Without the passphrase a backup cannot be restored.** Keep a written copy in a sealed envelope in
> the club safe, and a second copy with the club's senior management.

## Schedule & retention

| What | When | Where |
|---|---|---|
| Automatic backup (`AUTO`) | Daily at 02:15 (`kda-cmis-daily.timer` or the `scheduler` container) | `BACKUP_DIR` |
| Mirror copy | Immediately after each backup; checksum compared | `BACKUP_MIRROR_DIR` (second disk or NAS) |
| Verification | Immediately after creation: checksum, decryption, archive contents and `pg_restore --list` | Status shown in **Settings → Backups** |
| Manual backup | Any time: **Settings → Backups → Create backup**, or `deploy/scripts/backup_now.sh` | `BACKUP_DIR` |
| Retention | Automatic backups older than `backup_retention_days` (default 30) are removed, but the newest `backup_min_keep` (default 7) are always kept. Manual backups are never deleted automatically. | Settings |

If a backup fails, an alert appears in **Notifications** for administrators and the failure is written
to the audit log.

**Recommended off-site step:** once a week, copy the newest `.kdabak` file to an encrypted USB drive and
store it away from the server room. The file is already encrypted.

## Checking backups

```bash
cd /opt/kda-cmis/app
sudo -u kda /opt/kda-cmis/venv/bin/python manage.py verify_backups
```

This re-verifies every retained backup. You can also click **Verify** in Settings → Backups.

## Restoring

Restore is only possible from the command line, by design: it replaces the live data.

### Full restore onto the same server

```bash
sudo deploy/scripts/restore.sh /srv/kda-cmis/backups/kda_cmis_20261209_021500_auto.kdabak
```

The script stops the application, asks for confirmation, decrypts the backup, checks the checksum,
restores the database in a single transaction (`pg_restore --clean --single-transaction`), restores the media
files and restarts the application.

### Restore test (recommended monthly)

This restores into a **separate** database without touching live data:

```bash
sudo -u postgres createdb -O kda_app kda_restore_test
cd /opt/kda-cmis/app
sudo -u kda /opt/kda-cmis/venv/bin/python manage.py restore_db <file.kdabak> --target-db kda_restore_test --no-media --yes
sudo -u postgres psql kda_restore_test -c "select count(*) from members_member"
sudo -u postgres dropdb kda_restore_test
```

### Disaster recovery (server lost)

1. Install a new server following [01_INSTALLATION.md](01_INSTALLATION.md), using the **same**
   `BACKUP_PASSPHRASE`.
2. Copy the newest backup from the mirror disk or NAS, or from the off-site USB drive.
3. Run `sudo deploy/scripts/restore.sh <file>`.
4. Sign in and check the dashboard figures and the latest receipts.

**Recovery point:** at most 24 hours with daily backups. Before major work (imports, year-end), take
a manual backup.

### Docker Compose

```bash
docker compose exec web python manage.py backup_db
docker compose stop web scheduler
docker compose run --rm web python manage.py restore_db /srv/kda-cmis/backups/<file>.kdabak --yes
docker compose start web scheduler
```

## Tested behaviour

The automated tests (`tests/test_backup_concurrency.py`) check the following on PostgreSQL 16:

* An encrypt/decrypt round trip works; a wrong passphrase is rejected; a truncated file is rejected.
* Creating a backup verifies it automatically and writes the mirror copy.
* The backup file does not contain readable member data.
* A full restore into a scratch database reproduces the member and due records.
* A single changed byte makes verification fail.
* Backups are refused when no passphrase is configured.
