# Administrator Manual

This manual is for the **system administrator**: the super-administrator account, typically IT or the club secretary.

## First-time setup

1. Sign in with the superuser created during installation.
2. **Settings → Club profile**: club name, address, phone, e-mail, logo, receipt header and footer, card
   title, footer and accent colour, member ID prefix and digits.
3. **Settings → Membership categories & plans**: review the *suggested* categories and enter the
   **official** plans and fees. All fees start at 0. See [Policy items](#policy-items-requiring-confirmation).
4. **Settings → Payment types & methods**: confirm which types allow partial payment, and which methods require a
   reference number.
5. **Facilities**: enter each facility with its tariff, charge unit, hours, capacity, buffers, notice period,
   maximum advance days, approval requirement and booking rules.
6. **Staff Management**: create a personal account for every staff member and assign a role. Never share accounts.
7. **Settings → Backups**: click *Create backup*, then do a restore test (see [03_BACKUP_RECOVERY.md](03_BACKUP_RECOVERY.md)).
8. Import existing member records (see [Member import](#member-import)).

## Roles and permissions

Roles are permission groups. They are seeded by `python manage.py setup_system` and can be edited under
*Staff Management → Roles*. Running `setup_system` again never overwrites a role you have edited.

| Role | Main rights |
|---|---|
| **Super Administrator** (superuser flag) | Everything, including staff, settings, backups and audit |
| **Club Manager** | All operations: members, memberships (including approval and configuration), payments (including finalise and reverse), bookings (including approval and **rule overrides**), facilities, visitors, all reports, audit view, imports |
| **Membership Officer** | Members (including sensitive data), memberships, cards, record (not finalise) payments, view bookings, reports, upload imports |
| **Accounts Officer** | View members, record, **finalise**, reverse and refund payments, financial reports |
| **Booking Officer** | View members, create, edit and approve bookings, record payments, reports |
| **Reception Staff** | View members (masked CNIC and phone), view bookings, register visitors and check-ins |

The individual permissions are listed on the role edit page (29 in total; for example *Finalise payments and
issue receipts* or *Override booking restrictions with a reason*). You can also grant extra permissions
to a single staff account.

**Staff accounts:** create, edit, deactivate (a deactivated account cannot sign in; its history is kept),
reset the password (the user must change it at next sign-in), and view **login history** (successful and failed
attempts and lockouts, with IP address).

## Settings reference

| Setting | Default | Meaning |
|---|---|---|
| Member ID prefix / digits | `KOC` / 5 | New IDs look like `KOC-00001`. Imported legacy IDs are kept as they are. |
| Expiry alert days | `30,15,7` | When expiry notifications are raised |
| Dues alert days | 30 | Dues older than this raise an alert |
| Booking reminder days | 2 | Upcoming booking reminders |
| Visitor CNIC required | No | Makes CNIC mandatory on visitor registration |
| Allow future-dated member registration dates | No | Authorised exception: lets staff enter a registration date later than today |
| Visitor retention days | 730 | Visit records older than this can be purged (*Visitors → Purge*) |
| Backup retention days / minimum kept | 30 / 7 | Automatic backup clean-up |
| Receipt and card texts, colour | – | Printed on receipts and ID cards |

Server-level settings (network allow-list, session timeout, lockout, upload limits, backup folders and
passphrase) are in the `.env` file. See [01_INSTALLATION.md](01_INSTALLATION.md).

## Public (non-member) bookings

Each facility has a **Members only** setting (*Facilities → Edit*).
* **Ticked** (the default): only members can be booked. This applies to banquet halls, guest rooms, conference
  rooms and anything else you have not changed.
* **Unticked**: staff can also book the facility for non-members (the general public). The customer's name and an
  11-digit `03…` mobile number are stored on the booking. Every other rule still applies, to members and
  non-members alike: no overlapping bookings (also enforced by the database), operating hours, maintenance and
  unavailable periods, capacity, minimum and maximum duration, the advance-booking limit and the approval setting.
  A members-only facility can never be booked for a non-member, not even with a manager override.

**Min advance hours** is set per facility. `0` allows same-day and immediate bookings.

Upgrading to version 1.4.0 changes two settings once, only for facilities whose name contains "Football" or
"Tennis": **Members only** is unticked and **Min advance hours** is set to 0. All other facilities keep their
settings. You can change both settings afterwards, and set up any other facility the same way.

Charges and payments of non-member bookings belong to the booking rather than to a member record. Record them
from the booking page.

## Branding (logo)

If the logo does not appear, check the version at the bottom of the sidebar or login page first (see
*Updating an existing copy* in the README). `python manage.py check` warns when the logo file is missing
(`kda.W001`) or when a production server's collected static files do not include it (`kda.W002`: run
`collectstatic`).

The official KDA logo is stored once, at `static/img/branding/kda-logo.png`, and is used from there for:
the sidebar and mobile top bar, the login page, the browser tab icon (favicon, including `/favicon.ico`), the
card-verification page, every printable page (payment receipt, member profile, report print, visitor pass,
booking confirmation), and the PDFs (membership card, payment receipt, report exports).

All of these go through one helper (`core/branding.py`) and one template (`templates/partials/brand_logo.html`).
The image is only ever scaled in proportion: it is never cropped, stretched or recoloured. On the navy header bands
it sits on a white tile with a thin gold edge, so its own colours stay readable.

To change the logo, do either of these:

* **Without touching files:** upload an image in **Settings → Club profile → Logo**. An uploaded logo takes
  precedence everywhere. Clear it to go back to the official file.
* **For the whole installation:** replace `static/img/branding/kda-logo.png` with the new image (keep the
  file name), then run `python manage.py collectstatic` on production servers.

The supplied logo file is 190 × 193 pixels. It looks sharp on screen and at card size, but on a large print a
higher-resolution PNG (about 800 px or more, transparent background) would print more crisply. Replace the file
as described above if the club has one.

## Member import

Use this to bring in members from existing Excel or CSV registers.

1. *Members → Import → Download template* ([docs/member_import_template.xlsx](member_import_template.xlsx)).
   Your own file with different column names also works.
2. **Upload** the .xlsx or .csv file (maximum 5,000 rows per file).
3. **Map columns**: the system suggests a mapping from the header names, which you can correct. Required: *Full Name, Mobile,
   Category*. An existing **Member ID** column keeps the club's official numbers.
4. **Preview & validation**: every row is checked (CNIC format, dates, phone, category or plan exists,
   status). Rows are marked **Valid**, **Invalid** (with reasons) or **Duplicate** (member ID or CNIC already in the system or
   repeated in the file, or same name and mobile as an existing member). You can exclude individual rows and download an
   **issues report** (Excel).
5. **Approve** (requires *Approve member imports*): valid rows are created. Existing members are
   **never overwritten**. Each imported member gets a *Migrated* history entry naming the file and row.
6. Every batch is kept under *Imports* (who uploaded and approved it, and the counts) and is audit-logged.

Take a manual backup before a large import.

## Audit logs

*Audit Logs* shows who did what and when, from which IP, with before and after values for edits. You can filter by
user, action, record type and date, and export the results. Entries **cannot be changed or deleted**: the database itself
rejects UPDATE and DELETE on the audit table.

## Daily tasks

`manage.py run_daily_tasks` runs at 02:15 through the systemd timer or Docker scheduler. It refreshes
notifications, creates and verifies the automatic encrypted backup with its mirror copy, and applies retention.
Check it with `systemctl list-timers kda-cmis-daily.timer` and `journalctl -u kda-cmis-daily`.

## Checking existing contact numbers

`python manage.py check_member_contacts` lists every member whose CNIC, mobile, alternative or emergency
number breaks the current rules. For example, numbers saved by an older version that accepted 7–15 digits.
It changes nothing. Open each listed member and correct the number with **Edit Member**: the form will not save
until the numbers are valid.

## Troubleshooting

| Symptom | Check |
|---|---|
| "Access denied – device not authorised" | The PC's IP is not in `ALLOWED_CLIENT_NETWORKS`, or it changed (set a DHCP reservation) |
| Browser certificate warning | Install `kda-cmis.crt` on that PC as a trusted root |
| Staff member locked out | Wait 15 minutes, or reset their password (failed attempts are listed in Login history) |
| Backup shows *VERIFY_FAILED* | Disk space, `BACKUP_PASSPHRASE` changed, or `pg_dump` version mismatch (`PG_BIN_DIR`) |
| Site down | `sudo systemctl status kda-cmis nginx postgresql`; logs in `/var/log/kda-cmis/` |

## Policy items requiring confirmation

The system was built **without inventing official club rules**. The following are configurable, and
the values shipped are only placeholders. **The club management must confirm or enter each one**
before go-live:

| # | Item | Where | Shipped value |
|---|---|---|---|
| 1 | Membership categories (Regular, Officer, Associate, Retired, Honorary, Family, Dependent) | Settings → Membership | Suggested names only |
| 2 | Membership plans, durations and **all fees** (registration, membership, renewal) | Settings → Membership | None (fees 0) |
| 3 | Eligibility rules for each category | Category description | Not defined |
| 4 | Payment types allowing partial payment | Settings → Payments | Registration: full only; others: partial allowed |
| 5 | Payment methods accepted, and which need a reference | Settings → Payments | Cash; Bank Transfer and Cheque (reference required) |
| 6 | Facility list, tariffs, hours, capacity, setup and cleanup buffers, notice period, advance-booking limit, approval requirement, members-only or public | Facilities | None (Football and Tennis Court set to public and 0 h notice on request) |
| 7 | Advance payment percentage for bookings | Facility form | 0 |
| 8 | Booking cancellation and refund policy | Facility booking rules text; applied by staff | Not defined (refunds are manual) |
| 9 | Treatment of expired memberships: grace period, suspension policy | Staff procedure | No automatic suspension |
| 10 | Expiry alert thresholds | Settings | 30, 15, 7 days |
| 11 | Visitor CNIC requirement and visitor data retention period | Settings | Not required; 730 days |
| 12 | Member ID format for new members | Settings | `KOC-00001` |
| 13 | Receipt and membership card wording, logo, colours | Settings | Generic text |
| 14 | Staff roles and their permissions | Staff Management → Roles | Matrix above |
| 15 | Backup retention and off-site copy procedure | Settings and procedure | 30 days, keep 7 |
| 16 | Session timeout and lockout thresholds | `.env` | 30 min; 5 attempts / 15 min |
| 17 | Whether future-dated registration dates are ever permitted | Settings | Not permitted |

Demo data (`seed_demo_data`) uses **illustrative** fees, marked "DEMO". It is for training databases only.
