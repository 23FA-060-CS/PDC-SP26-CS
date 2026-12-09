# Technical Documentation

## Architecture

The system is a **modular monolith**: one Django project with one app per business domain. Pages are
rendered on the server with Django templates and Bootstrap 5, and small, dependency-free JavaScript
enhancements are added (`static/js/app.js`). There is no SPA, no build step and no CDN, so the whole UI works offline.

```
Browser (2 office PCs) --HTTPS--> nginx --> Gunicorn --> Django apps --> PostgreSQL 16
                                    |                       |
                                    +-- /static/            +-- media/protected/ (X-Accel-Redirect after auth)
```

### Project layout

```
kda_officers_club/
├── config/            settings (env-driven), urls, wsgi
├── core/              settings singleton, counters, RBAC, middleware, exports, backup engine,
│                      dashboard, global search, management commands
├── accounts/          custom User, login (rate-limited), staff & roles, login history
├── audit/             append-only AuditLog (+ PostgreSQL trigger), log/snapshot/diff services
├── members/           Member, Dependent, MemberDocument, MembershipCard (+QR), MemberCheckIn
├── memberships/       categories, plans, immutable MembershipRecord, lifecycle services
├── finance/           PaymentCategory, PaymentMethod, Due, Payment, PaymentAdjustment, receipts
├── facilities/        FacilityType, Facility, MaintenanceRecord
├── bookings/          Booking (+exclusion constraint), BookingHistory, rules engine, calendar
├── visitors/          Visitor, Visit (passes)
├── notifications/     Notification, NotificationRead, rule-based generation
├── reports/           report registry (20 reports) + CSV/XLSX/PDF/print
├── imports/           ImportBatch, ImportRow, mapping/validation/approval pipeline
├── templates/ static/ UI (vendored Bootstrap, Chart.js, Font Awesome, Inter font)
├── tests/             automated test-suite (PostgreSQL)
├── deploy/            nginx, systemd, docker entrypoint, scripts
└── docs/
```

### Layering rule

Views handle HTTP, forms and permissions. **All business rules live in `services.py`** in each app: for
example `finance.services.record_payment`, `bookings.services.create_booking` and
`memberships.services.renew_membership`. Services are wrapped in `transaction.atomic`, lock the rows they
change, write the domain history, and call `audit.log()`. Management commands, imports and views all use the
same services, so the rules are enforced the same way everywhere.

## Data model (ER diagram)

```mermaid
erDiagram
    User ||--o{ LoginHistory : has
    User ||--o{ AuditLog : performs
    MembershipCategory ||--o{ MembershipPlan : offers
    MembershipCategory ||--o{ Member : classifies
    MembershipPlan ||--o{ Member : "current plan"
    Member ||--o{ MembershipRecord : "lifecycle history"
    MembershipPlan ||--o{ MembershipRecord : ""
    Member ||--o{ Dependent : has
    Member ||--o{ MemberDocument : has
    Member ||--o{ MembershipCard : "issued (one active)"
    Member ||--o{ MemberCheckIn : visits
    Member ||--o{ Due : owes
    PaymentCategory ||--o{ Due : types
    MembershipRecord |o--o{ Due : "fee for"
    Member ||--o{ Payment : pays
    Due |o--o{ Payment : settles
    PaymentMethod ||--o{ Payment : via
    PaymentCategory ||--o{ Payment : types
    Payment ||--o{ PaymentAdjustment : "reversal/refund/note"
    FacilityType ||--o{ Facility : groups
    Facility ||--o{ MaintenanceRecord : schedules
    Facility ||--o{ Booking : reserved
    Member ||--o{ Booking : makes
    Booking ||--o{ BookingHistory : history
    Booking |o--o{ Due : charges
    Booking |o--o{ Payment : "paid by"
    Visitor ||--o{ Visit : makes
    Member |o--o{ Visit : "visited member"
    Notification ||--o{ NotificationRead : "read by"
    User ||--o{ NotificationRead : ""
    ImportBatch ||--o{ ImportRow : contains
    ImportRow |o--o| Member : created

    Member {
        string member_id UK "KOC-00001 or legacy"
        string cnic UK "nullable-unique"
        string status "PENDING/ACTIVE/SUSPENDED/CANCELLED/EXPIRED"
        date membership_start
        date membership_expiry
        bool is_archived
    }
    Booking {
        string reference UK
        datetime start
        datetime end
        string status
        decimal charges
    }
    Payment {
        string transaction_id UK
        string receipt_number UK
        string idempotency_key UK
        string status "PENDING/COMPLETED/REVERSED/(PARTIALLY_)REFUNDED/CANCELLED"
        decimal amount
    }
    Due {
        string reference UK
        decimal amount
        bool is_waived
    }
```

Support tables: `ClubSettings` (singleton), `Counter` (gap-free sequences), `BackupRecord`,
`Capability` (unmanaged holder of the 29 custom permissions).

### History preservation

* `MembershipRecord`, `PaymentAdjustment`, `BookingHistory` and `AuditLog` are **append-only**. Their models
  raise an error on update or delete, and `AuditLog` is also protected by a PostgreSQL trigger
  (`audit/migrations/0002_immutable_trigger.py`).
* Members are **archived**, never deleted. Payments are never edited after finalisation: corrections are
  adjustment rows. `Payment.member_name` keeps the payer's name as it was at the time of payment.
* Paid and outstanding amounts are **always computed** from payment and adjustment rows, never stored as
  editable totals. This avoids figures drifting out of step.

## Key mechanisms

### Concurrency

Two devices work on one database at the same time. These mechanisms keep the data consistent:

| Risk | Protection |
|---|---|
| Two bookings for the same slot | `SELECT … FOR UPDATE` on the Facility row serialises booking attempts per facility; the application checks overlap including buffers; **PostgreSQL `ExclusionConstraint`** (`btree_gist`, `tstzrange && + facility =`, CONFIRMED rows only) as the last line of defence, translated into a friendly validation error |
| Double-click or resubmitted payment | Hidden `idempotency_key` (UUID) per form, with a unique constraint. A repeat returns the original payment |
| Two cashiers over-paying one due | The Due row is locked during validation; pending payments reserve their amount |
| Duplicate receipt, transaction or member numbers | `Counter` rows locked with `select_for_update` produce gap-free yearly sequences (`RCP-2026-000001`) |
| Status changes racing | Lifecycle services lock the Member, Booking or Payment row and re-check the current status |

### Effective membership status

Stored status changes only through explicit staff actions. A record that is `ACTIVE` with an expiry
date in the past is shown and counted as **Expired**, through the `MemberQuerySet.effective_*` methods and
`Member.effective_status`. This follows the requirement: no automatic suspension.

### Access control

* Custom permissions are defined on `core.Capability`. Roles are Django Groups (`core/permissions.py: ROLE_MATRIX`).
* `@require_cap(...)` is applied to every view. Sensitive services check permissions again
  (`finalize_payment`, `reverse_payment`, `override_booking_rules`).
* `AllowedNetworkMiddleware` enforces the device allow-list. `client_ip()` trusts `X-Real-IP` only from
  `TRUSTED_PROXIES` (IPs or CIDRs).
* Protected files (photos, documents, import files) are under `media/protected/` and served by
  permission-checked views, which use `X-Accel-Redirect` in production.

### Notifications

`notifications.services.refresh_system_notifications()` is rule-based: expiry buckets, expired members,
pending applications or bookings, booking reminders, overdue dues. Each alert has a `dedupe_key`, so running it
again creates nothing new, and an `audience_cap`, so only roles with that permission see it. It runs at most once an
hour on page loads, and daily from `run_daily_tasks`.

### Reports and exports

`reports/registry.py` registers each report with its title, group, required permissions, filters and a function
returning headers, rows, totals and an optional chart. `core/exports.py` renders the same data as CSV (UTF-8 BOM,
formula-injection guard), XLSX (OpenPyXL, styled header, totals) or PDF (ReportLab, landscape table). The
print view uses the HTML template with print CSS.

### Backups

`core/backup.py` runs `pg_dump -Fc` and tars it with `media/` and `manifest.json`. The result is encrypted with
AES-256-GCM using a scrypt-derived key, in 1 MiB chunks; each chunk's index is authenticated and a final
terminator chunk detects truncation. Each backup is then verified (checksum, decryption, archive, `pg_restore --list`), mirrored,
and pruned by retention. Details are in [03_BACKUP_RECOVERY.md](03_BACKUP_RECOVERY.md).

## UI design system

* **Palette** (CSS variables in `static/css/app.css`): navy `#0b1f3a` / `#061327` (sidebar, primary
  buttons, headings), gold `#c9a54c` (accents, active navigation, primary money actions), white cards on light
  grey `#f5f7fa`, semantic green, amber and red for status badges.
* **Typography:** Inter (vendored), 0.9 rem base, tabular figures for amounts.
* **Layout:** fixed navy sidebar grouped by Overview / Membership / Operations / Insights & Admin; top bar
  with global search (`/` or Ctrl+K), notification dropdown and user menu; page header with breadcrumbs and
  primary actions; filter bar card; table cards with sortable headers, clickable rows and pagination.
* **Components:** KPI tiles, status badges (one mapping for all modules, `{{ status|badge }}`), reason modals
  for every destructive or exceptional action, empty states, print stylesheet (`print_base.html`) for
  receipts, passes, profiles and reports.
* **Charts:** Chart.js with a shared default theme (`KDA.palette`), fed from server-computed JSON
  (`json_script`). No figures are calculated in the browser.
* **Responsive:** sidebar collapses on screens narrower than 992 px; tables scroll horizontally.

## Configuration (environment variables)

All variables are documented in `.env.example`. Secrets (`DJANGO_SECRET_KEY`, `POSTGRES_PASSWORD`,
`BACKUP_PASSPHRASE`) exist only in `.env`. The app refuses to start without `DJANGO_SECRET_KEY` unless
`DJANGO_DEBUG=1` or `DJANGO_TESTING=1` is set.

## Management commands

| Command | Purpose |
|---|---|
| `setup_system` | Idempotent: roles, permissions, suggested categories, payment types and methods, facility types (no fees) |
| `seed_demo_data [--force]` | Training data with illustrative fees and demo staff (`DemoPass#2026`) |
| `run_daily_tasks [--skip-backup]` | Notifications, automatic backup, retention |
| `backup_db [--kind] [--no-media]` | Manual encrypted backup |
| `verify_backups` | Re-verify all retained backups |
| `restore_db FILE [--target-db] [--no-media] [--yes]` | Restore a backup (destructive for the target) |

## Extending

* **New report:** add a function with the `@report(...)` decorator in `reports/registry.py`. It appears
  automatically in the Reports index with every export format.
* **New permission:** add it to `Capability.Meta.permissions`, run `makemigrations core`, and assign it in Roles.
* **New payment type:** add it in Settings. Code relies only on the `code` values of the system types
  (`REGISTRATION`, `MEMBERSHIP`, `RENEWAL`, `MONTHLY`, `BOOKING`, `EVENT`, `FACILITY`, `OTHER`).
