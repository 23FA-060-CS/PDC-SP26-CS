# LAN Deployment & Security Guide

## Topology

```
          Office PC 1 (192.168.1.21)        Office PC 2 (192.168.1.22)
                    \                              /
                     \  HTTPS (443) over the LAN  /
                      v                          v
              +-------------------------------------------+
              |  CMIS server (192.168.1.10, Ubuntu)       |
              |  ufw: 443/80 only from PC1 & PC2          |
              |  nginx  --TLS, static, X-Accel media-->   |
              |  gunicorn (127.0.0.1:8000) Django app     |
              |  PostgreSQL 16 (127.0.0.1:5432 only)      |
              |  /srv/kda-cmis/{media,backups}            |
              +-------------------------------------------+
                         |  mirror copy
                         v
                 Second disk / NAS (/mnt/kda-backup-mirror)
```

There is one central database. Both office PCs work against it at the same time and see each other's
changes immediately. Concurrency is handled on the server with row locks, database constraints
and idempotent payment submission (see [06_TECHNICAL.md](06_TECHNICAL.md#concurrency)).

## Restricting access to the authorised devices

Access is restricted in **three independent layers**:

| Layer | Where | Setting |
|---|---|---|
| Firewall | Ubuntu `ufw` | `deploy/scripts/firewall.sh <pc1-ip> <pc2-ip>` |
| Web server | nginx | Uncomment the `allow` / `deny all` lines in the site config |
| Application | Django middleware | `ALLOWED_CLIENT_NETWORKS=192.168.1.21/32,192.168.1.22/32` in `.env` |

Any other device receives *Access denied*. Give the two office PCs **DHCP reservations or static IPs**
so that their addresses never change.

The database is never exposed: PostgreSQL listens on `127.0.0.1` only (the Ubuntu default), port 5432
is denied by the firewall, and under Docker the database sits on an internal network with no published port.

## HTTPS

`deploy/scripts/make_cert.sh <server-ip> [hostname]` creates a 5-year internal certificate. Install the
`.crt` on each office PC as a trusted root. Then set in `.env`:

```
USE_HTTPS=1            # secure cookies + proxy SSL header
SECURE_SSL_REDIRECT=0  # nginx already redirects 80 -> 443
USE_X_ACCEL_REDIRECT=1 # nginx streams protected files after Django authorises
```

## Application security controls

| Control | Implementation |
|---|---|
| Passwords | Django PBKDF2 hashing; minimum 10 characters, common-password, all-numeric and similarity checks; forced change on first login or after an admin reset |
| Brute-force protection | Lock after `LOGIN_MAX_FAILED_ATTEMPTS` (default 5) failures per username, or 15 per IP, for `LOGIN_LOCKOUT_MINUTES` |
| Sessions | Idle timeout `SESSION_IDLE_TIMEOUT_SECONDS` (default 30 min, sliding); cookies are HttpOnly, SameSite=Lax and Secure over HTTPS; logout by POST only |
| Authorisation | Every view checks a capability on the server (`require_cap`); service functions re-check sensitive rights (finalise, reverse, override) |
| CSRF / XSS / clickjacking | Django CSRF middleware, auto-escaping templates, `X-Frame-Options: DENY`, CSP header in nginx |
| Uploads | Extension allow-list and size limits; images decoded and verified with Pillow; random file names; stored under `media/protected/`, never served directly |
| Sensitive data | CNIC and phone numbers are masked for roles without `view_sensitive`; QR verification reveals name, ID, category, status and expiry only |
| Audit | Append-only log of logins, changes, payments, exports and backups (DB trigger blocks UPDATE and DELETE) |
| Secrets | Read only from `.env` / environment variables; `.env` is excluded from git and should be `chmod 600` |
| CSV / Excel exports | Formula-injection guard (text cells beginning with `=`, `+`, `-` or `@` are prefixed with `'`) |

## Operations checklist

* [ ] Static IP for the server and DHCP reservations for both PCs
* [ ] `.env` filled in, `chmod 600`, owned by `kda`
* [ ] Firewall applied; `sudo ufw status` reviewed
* [ ] Certificate installed on both PCs; padlock shown in the browser
* [ ] `python manage.py check --deploy` reviewed
* [ ] Mirror disk mounted at boot (`/etc/fstab`) and writable by `kda`
* [ ] First backup created and **restore test** done (see [03_BACKUP_RECOVERY.md](03_BACKUP_RECOVERY.md))
* [ ] Server and network switch on a UPS
