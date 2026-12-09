"""Encrypted backup & restore of the PostgreSQL database and uploaded media.

File format (.kdabak):
    b"KDABAK1\\n" | salt(16) | repeated [uint32 length | nonce(12) | AES-256-GCM ciphertext+tag]
Key = scrypt(BACKUP_PASSPHRASE, salt). Plaintext is a tar.gz with db.dump
(pg_dump custom format), media/ and manifest.json.
"""
import hashlib
import io
import json
import os
import shutil
import struct
import subprocess
import tarfile
import tempfile
from datetime import timedelta
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from django.conf import settings
from django.db import connection
from django.utils import timezone

MAGIC = b"KDABAK1\n"
CHUNK = 4 * 1024 * 1024


class BackupError(Exception):
    pass


def _key(passphrase, salt):
    if not passphrase:
        raise BackupError("BACKUP_PASSPHRASE is not configured; backups must be encrypted.")
    return Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(passphrase.encode())


def encrypt_file(src, dst, passphrase):
    salt = os.urandom(16)
    aes = AESGCM(_key(passphrase, salt))
    with open(src, "rb") as fi, open(dst, "wb") as fo:
        fo.write(MAGIC + salt)
        idx = 0
        while True:
            block = fi.read(CHUNK)
            if not block:
                break
            nonce = os.urandom(12)
            ct = aes.encrypt(nonce, block, struct.pack(">Q", idx))  # chunk index as AAD prevents reordering
            fo.write(struct.pack(">I", len(ct)) + nonce + ct)
            idx += 1
        # terminator chunk authenticates the end of the stream (prevents truncation)
        nonce = os.urandom(12)
        ct = aes.encrypt(nonce, b"", struct.pack(">Q", idx) + b"END")
        fo.write(struct.pack(">I", len(ct)) + nonce + ct)


def decrypt_file(src, dst, passphrase):
    with open(src, "rb") as fi, open(dst, "wb") as fo:
        head = fi.read(len(MAGIC))
        if head != MAGIC:
            raise BackupError("Not a KDA CMIS backup file.")
        aes = AESGCM(_key(passphrase, fi.read(16)))
        idx = 0
        ended = False
        while True:
            hdr = fi.read(4)
            if not hdr:
                break
            (n,) = struct.unpack(">I", hdr)
            nonce, ct = fi.read(12), fi.read(n)
            try:
                if n == 16:  # empty payload = terminator
                    aes.decrypt(nonce, ct, struct.pack(">Q", idx) + b"END")
                    ended = True
                    break
                fo.write(aes.decrypt(nonce, ct, struct.pack(">Q", idx)))
            except Exception:
                raise BackupError("Decryption failed: wrong passphrase or corrupted backup.")
            idx += 1
        if not ended:
            raise BackupError("Backup file is truncated.")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _pg(cmd):
    return str(Path(settings.PG_BIN_DIR) / cmd) if settings.PG_BIN_DIR else cmd


def _pg_env(db=None):
    db = db or settings.DATABASES["default"]
    env = os.environ.copy()
    env.update({"PGPASSWORD": db.get("PASSWORD", ""), "PGHOST": db.get("HOST") or "localhost",
                "PGPORT": str(db.get("PORT") or 5432), "PGUSER": db.get("USER", "")})
    return env


def backup_dir():
    d = Path(settings.BACKUP_DIR)
    d.mkdir(parents=True, exist_ok=True)
    return d


def create_backup(kind="MANUAL", user=None, include_media=True):
    from .models import BackupRecord
    passphrase = settings.BACKUP_PASSPHRASE
    if not passphrase:
        raise BackupError("BACKUP_PASSPHRASE is not configured; refusing to create an unencrypted backup.")
    stamp = timezone.localtime().strftime("%Y%m%d_%H%M%S")
    name = f"kda_cmis_{stamp}_{kind.lower()}.kdabak"
    dest = backup_dir() / name
    db = settings.DATABASES["default"]
    with tempfile.TemporaryDirectory() as tmp:
        dump = Path(tmp) / "db.dump"
        r = subprocess.run([_pg("pg_dump"), "-Fc", "--no-owner", "-f", str(dump), db["NAME"]], env=_pg_env(),
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise BackupError(f"pg_dump failed: {r.stderr.strip()[:500]}")
        manifest = {"created_at": timezone.now().isoformat(), "database": db["NAME"], "kind": kind,
                    "dump_sha256": sha256(dump), "include_media": include_media,
                    "app": "KDA Officers Club CMIS", "format": 1}
        tar_path = Path(tmp) / "bundle.tar.gz"
        with tarfile.open(tar_path, "w:gz") as tar:
            tar.add(dump, arcname="db.dump")
            if include_media and Path(settings.MEDIA_ROOT).exists():
                tar.add(settings.MEDIA_ROOT, arcname="media")
            data = json.dumps(manifest, indent=2).encode()
            info = tarfile.TarInfo("manifest.json")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        encrypt_file(tar_path, dest, passphrase)
    rec = BackupRecord.objects.create(filename=name, kind=kind, size_bytes=dest.stat().st_size, sha256=sha256(dest),
                                      encrypted=True, created_by=user)
    try:
        verify_backup(rec)
    except BackupError as e:
        rec.status = "VERIFY_FAILED"
        rec.notes = str(e)
        rec.save(update_fields=["status", "notes"])
    if settings.BACKUP_MIRROR_DIR:
        try:
            mirror = Path(settings.BACKUP_MIRROR_DIR)
            mirror.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dest, mirror / name)
            if sha256(mirror / name) == rec.sha256:
                rec.mirrored = True
                rec.save(update_fields=["mirrored"])
        except OSError as e:
            rec.notes = (rec.notes + f"\nMirror copy failed: {e}").strip()
            rec.save(update_fields=["notes"])
    return rec


def verify_backup(rec):
    """Checks checksum, decrypts, validates archive & manifest, and asks pg_restore to read the dump."""
    path = backup_dir() / rec.filename
    if not path.exists():
        raise BackupError("Backup file not found.")
    if rec.sha256 and sha256(path) != rec.sha256:
        raise BackupError("Checksum mismatch: backup file has been altered or corrupted.")
    with tempfile.TemporaryDirectory() as tmp:
        plain = Path(tmp) / "bundle.tar.gz"
        decrypt_file(path, plain, settings.BACKUP_PASSPHRASE)
        with tarfile.open(plain, "r:gz") as tar:
            names = tar.getnames()
            if "db.dump" not in names or "manifest.json" not in names:
                raise BackupError("Archive is missing db.dump or manifest.json.")
            manifest = json.load(tar.extractfile("manifest.json"))
            tar.extract("db.dump", tmp, filter="data")
        if sha256(Path(tmp) / "db.dump") != manifest.get("dump_sha256"):
            raise BackupError("Database dump checksum mismatch.")
        r = subprocess.run([_pg("pg_restore"), "--list", str(Path(tmp) / "db.dump")], capture_output=True, text=True)
        if r.returncode != 0 or "TABLE DATA" not in r.stdout:
            raise BackupError(f"pg_restore could not read the dump: {r.stderr.strip()[:300]}")
    rec.verified = True
    rec.verified_at = timezone.now()
    rec.status = "OK"
    rec.save(update_fields=["verified", "verified_at", "status"])
    return True


def restore_backup(path, passphrase, target_db=None, restore_media=True, db_settings=None):
    """Restores a backup into `target_db` (default: the configured database).
    Run only from the command line by a system administrator."""
    db = dict(db_settings or settings.DATABASES["default"])
    target = target_db or db["NAME"]
    with tempfile.TemporaryDirectory() as tmp:
        plain = Path(tmp) / "bundle.tar.gz"
        decrypt_file(path, plain, passphrase)
        with tarfile.open(plain, "r:gz") as tar:
            tar.extractall(tmp, filter="data")
        manifest = json.loads((Path(tmp) / "manifest.json").read_text())
        dump = Path(tmp) / "db.dump"
        if sha256(dump) != manifest.get("dump_sha256"):
            raise BackupError("Database dump checksum mismatch.")
        r = subprocess.run([_pg("pg_restore"), "--clean", "--if-exists", "--no-owner", "--single-transaction",
                            "-d", target, str(dump)], env=_pg_env(db), capture_output=True, text=True)
        if r.returncode != 0:
            raise BackupError(f"pg_restore failed: {r.stderr.strip()[:800]}")
        if restore_media and (Path(tmp) / "media").exists():
            dest = Path(settings.MEDIA_ROOT)
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copytree(Path(tmp) / "media", dest, dirs_exist_ok=True)
    return manifest


def apply_retention():
    from .models import BackupRecord, ClubSettings
    cfg = ClubSettings.load()
    cutoff = timezone.now() - timedelta(days=cfg.backup_retention_days)
    live = BackupRecord.objects.filter(deleted_at__isnull=True).order_by("-created_at")
    keep_ids = set(live.values_list("id", flat=True)[: cfg.backup_min_keep])
    removed = 0
    for rec in live.filter(created_at__lt=cutoff, kind=BackupRecord.AUTO).exclude(id__in=keep_ids):
        p = backup_dir() / rec.filename
        if p.exists():
            p.unlink()
        rec.deleted_at = timezone.now()
        rec.save(update_fields=["deleted_at"])
        removed += 1
    return removed
