# KDA Officers Club – Club Management Information System (CMIS)

A browser-based club management system for **KDA Officers Club**. It runs entirely on the club's own
local network (LAN): one office server holds a single PostgreSQL database and the
authorised office computers use the system through a web browser. It needs no cloud
services, no external APIs and no internet connection.

| Area | What it covers |
|---|---|
| Members | Registration, full profile, family/dependents, documents, photo, archive/restore, search, filters, export, print |
| Memberships | Configurable categories and plans, applications and approval, renewal, suspension, cancellation, expiry tracking (30/15/7-day alerts), complete history |
| Payments | Dues/invoices, full and partial payments, receipts (PDF), refunds, reversals, correction notes, finalisation by accounts staff, duplicate-submission protection |
| Bookings | Configurable facilities, approval workflow, day/week/month calendar, double-booking prevention including setup/cleanup buffers (enforced in the database), manager overrides with a recorded reason |
| Facilities | Facility types, tariffs, operating hours, capacity, maintenance schedules that block bookings |
| Visitors | Visitor passes, entry and exit, visitor history, member check-ins |
| ID cards | Printable membership cards (PDF) with a QR code that opens a verification page showing limited information only |
| Staff & roles | Staff accounts, roles and permissions enforced on the server, login history, forced password change |
| Reports | 20 reports with CSV, Excel, PDF and print output |
| Notifications | Expiry, dues, booking-approval and reminder alerts aimed at the roles that act on them |
| Audit | Append-only audit log, protected by a PostgreSQL trigger |
| Backup | Encrypted (AES-256-GCM) and verified backups, a mirror copy, retention, and tested restore |
| Import | Excel/CSV member import: template, column mapping, validation, duplicate detection, preview, approval, history; legacy member IDs are kept |

**Technology:** Django 5.2 LTS, PostgreSQL 16, Bootstrap 5, Chart.js, Font Awesome, ReportLab, OpenPyXL,
qrcode and Pillow. All front-end assets are stored in the project (`static/vendor/`), so the system
works offline. Production runs on Ubuntu with Gunicorn behind nginx (HTTPS), or with Docker Compose.

## Quick start (development / evaluation)

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # set DJANGO_DEBUG=1, DB credentials, BACKUP_PASSPHRASE
# PostgreSQL: create role + database (see docs/01_INSTALLATION.md)
python manage.py migrate
python manage.py setup_system        # roles, permissions, suggested defaults (no fees)
python manage.py createsuperuser
python manage.py runserver 0.0.0.0:8000
```

### Updating an existing copy

Every change is delivered on the branch `claude/keen-planck-nc416b` (the `main` branch does not contain the
system). To bring an existing copy up to date, stop the server, then in the project folder run:

```bash
git pull origin claude/keen-planck-nc416b
pip install -r requirements.txt
python manage.py migrate
python manage.py collectstatic --noinput   # production servers only
```

Restart the server and refresh the browser with Ctrl+F5. The version shown at the bottom of the sidebar and of
the login page must match `APP_VERSION` in `core/version.py` (currently **1.4.0**). Database records are kept.

For training data only: `python manage.py seed_demo_data`. This creates demo staff accounts with the
password `DemoPass#2026` and **illustrative fees that are not club policy**. Never run it on the live
database.

## Documentation

| Document | Audience |
|---|---|
| [docs/01_INSTALLATION.md](docs/01_INSTALLATION.md) | IT – installation on Ubuntu or with Docker |
| [docs/02_DEPLOYMENT_LAN.md](docs/02_DEPLOYMENT_LAN.md) | IT – LAN, HTTPS, firewall, restricting access to two devices |
| [docs/03_BACKUP_RECOVERY.md](docs/03_BACKUP_RECOVERY.md) | IT / administrator – backups, restore, disaster recovery |
| [docs/04_USER_MANUAL.md](docs/04_USER_MANUAL.md) | Club staff – daily use |
| [docs/05_ADMIN_MANUAL.md](docs/05_ADMIN_MANUAL.md) | System administrator – settings, roles, imports, **policy items to confirm** |
| [docs/06_TECHNICAL.md](docs/06_TECHNICAL.md) | Developers – architecture, ER diagram, design decisions |
| [docs/07_TESTING.md](docs/07_TESTING.md) | QA – automated test suite, results, manual acceptance checklist |
| [docs/member_import_template.xlsx](docs/member_import_template.xlsx) | Template for importing existing member records |

## Important: club policies

The system **does not invent official club policy**. Membership categories, plans, fees, booking
rules, retention periods and similar items are configurable. All shipped defaults are
*suggestions*, and every fee starts at 0 until the administrator enters the official tariff. The
list of items the club must confirm is in [docs/05_ADMIN_MANUAL.md](docs/05_ADMIN_MANUAL.md#policy-items-requiring-confirmation).

## Running the tests

```bash
DJANGO_TESTING=1 python manage.py test tests
```

The suite needs PostgreSQL, because it tests the exclusion constraint, the audit trigger, row locking and
backup/restore. Results and coverage are in [docs/07_TESTING.md](docs/07_TESTING.md).
