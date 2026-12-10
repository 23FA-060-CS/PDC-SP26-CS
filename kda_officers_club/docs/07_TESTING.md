# Testing Documentation

## Running the automated tests

```bash
DJANGO_TESTING=1 python manage.py test tests            # whole suite
DJANGO_TESTING=1 python manage.py test tests.test_bookings   # one module
```

* The tests need **PostgreSQL**. SQLite is deliberately not supported, because several protections are
  PostgreSQL features: the exclusion constraint, the audit trigger, `SELECT … FOR UPDATE` and `pg_dump`/`pg_restore`.
* The database role needs `CREATEDB`, because Django creates `test_<dbname>` and the backup test creates and
  drops a scratch database.
* `pg_dump` and `pg_restore` of the same major version as the server must be on `PATH` or in `PG_BIN_DIR`.

## Latest result

```
Environment: Python 3.13, Django 5.2.20, PostgreSQL 16, Ubuntu (development container)
Ran 153 tests in ~215 s
OK
```

## What is covered

| Module | Covers |
|---|---|
| `test_auth_security` | Login redirect; successful login (history and audit); wrong password; **rate limiting locks out even a correct password**; inactive users; POST-only logout; forced password change; password hashing; device allow-list middleware (blocked and allowed IPs, loopback); CNIC masking; `X-Real-IP` trusted only from a proxy (CIDR) |
| `test_permissions` | Server-side permission matrix for six roles across payments, bookings, staff, audit, members, backups, visitors and reports (each must get 200 or 403 exactly as specified); reception cannot finalise; an unauthorised POST is refused and changes nothing |
| `test_members_memberships` | Registration through the form (ID generation, CNIC and phone normalisation, expiry, history, fee dues); officer without approval right creates a pending application; duplicate and invalid CNIC (form and DB constraint); search by ID, name, CNIC and phone, plus global search; edits audited with a diff; archive and restore; month arithmetic; **date-based effective status without automatic suspension**; 7/15/30-day windows; renewal from current expiry and after a lapse; renewal through the view, audit log JSON-safe; suspend (reason required) and reinstate; application approval; immutable membership history; member-ID counter skips legacy IDs |
| `test_finance` | Full and partial payments and balances; overpayment refused; registration requires full payment; **idempotent duplicate submission**; cheque reference required; pending → finalise by accounts only, receipt number, no double finalise; pending payments reserve the balance; reversal (reason required, balance restored, adjustment immutable, no double reversal); partial and full refunds; revenue net of refunds; due must belong to the member; receipt PDF and amount in words; **double-POST of the payment form records one payment**; receipt HTML and PDF |
| `test_bookings` | Confirmed booking with reference, charge and due; booking history immutable; exact and partial overlap refused; **setup/cleanup buffer enforced**; other facility unaffected; cancellation frees the slot and waives the unpaid due; **DB exclusion constraint blocks overlap even when the application check is bypassed**; rule violations need an authorised manager **and** a reason; overrides can never bypass double booking; maintenance blocks bookings; capacity and past-date rules; approval workflow with competing pending requests; reschedule conflict check; per-hour charge rounding; calendar day/week/month and availability JSON; **two simultaneous booking threads → exactly one confirmed** |
| `test_backup_concurrency` | AES-GCM round trip and wrong passphrase; truncated file detected; **create → verify → mirror → restore into a scratch database → data matches**; backup file contains no readable member data; one flipped byte fails verification; refusal without a passphrase. **Two-device tests:** a payment on device A is visible on device B; two concurrent 8,000 payments against a 12,000 due → one accepted, one refused; the same submission from two devices is recorded once; reference numbers stay unique and gap-free under 8 parallel threads |
| `test_imports_audit_misc` | Import template download; full Excel import: auto column mapping, validation counts (2 valid, 1 invalid, 2 duplicate), CNIC error reported, approval, **legacy member ID preserved**, date parsing, MIGRATED history, existing member untouched, audit entry; CSV upload; non-spreadsheet rejected; approval requires its own permission. Audit log immutable in Python **and** at the SQL level (trigger); audit filter and CSV export. Card QR verification shows limited data, reflects suspension and superseded cards, and handles unknown tokens; card PDF. Visitor registration, pass number, repeat visitor recognised, pass page, exit. **Every one of the 20 reports renders and exports to CSV, XLSX and PDF**; expiry report content; CSV formula-injection guard |
| `test_member_validation` | Strict member fields on **both Add and Edit**: CNIC (13 valid/invalid formats; letters, symbols, wrong lengths, misplaced dashes rejected; auto-formatted; duplicate in either format rejected; database constraint message shown beside the field; simultaneous save from two devices becomes a form error, not a crash); mobile, alternative and emergency numbers (11 invalid variants including dashes, `+92`, spaces, wrong prefix and length); email; full name (Unicode letters allowed, digits and symbols rejected); future date of birth; future registration date unless the Settings exception is on; invalid fields highlighted (`is-invalid`, `aria-invalid`); placeholders and client hooks rendered; restricted role can edit without seeing CNIC; model-level validators; existing records still valid |
| `test_member_validation` (regression, v1.3.0) | Phone and CNIC boxes carry **no HTML `maxlength`** (a browser silently shortened over-long input into a different valid-looking value); 12–24-digit, 2–10-digit, letter, and Urdu/Arabic-Indic or full-width digit input rejected on Mobile, Alternative and Emergency on both Add and Edit, with the stored record unchanged; exact length message; extra CNIC digit rejected, not truncated; model validators reject a trailing newline and non-ASCII digits; member import uses the same strict rule (and restores the leading zero Excel drops from numeric cells); `check_member_contacts` lists invalid records without changing them |
| `test_branding` | Official logo asset present and unmodified (PNG, 190×193); logo and favicon on the login page, sidebar and mobile top bar; logo on the member print profile and receipt print page; `/favicon.ico` redirects to the logo; the receipt, membership card and report PDFs each embed the logo image; PDFs still render if the logo file is missing; a logo uploaded in Settings overrides the default everywhere, and a missing upload falls back to the official file |
| `test_public_bookings` | Non-member booking stores name, strict mobile and type, with a booking-owned charge (no member); member bookings unchanged; name/mobile rules (9 invalid cases); members-only facilities refuse non-members (no override); immediate and same-day booking with 0 h notice, notice still enforced when configured, past start refused; overlap with member and non-member bookings refused (also at database level); operating hours, maintenance, facility status, capacity, minimum/maximum duration; approval workflow; database consistency rules for customer type; edit and cancel; payments, receipt PDF and pages for non-member payers; form, filter, CSV export, search, availability check; reports split member / non-member; data migration changes only Football/Tennis; malformed ids on the payment page do not crash |
| `test_notifications` | Expiry alert bucketed (7 days → danger), de-duplicated on re-run, visible only to the right roles, stored status unchanged; unread count and mark-read; `run_daily_tasks` command |

## Additional verification performed

| Check | Method | Result |
|---|---|---|
| Every page renders for the administrator | Script requesting **178 URLs** (all list, detail, form, report, export and print pages) against demo data | 0 failures |
| Reception role restrictions | Same script as the reception user | Finance, staff, audit, financial reports, member creation and backups → 403; dashboard and visitors → 200 |
| Browser rendering | Playwright (Chromium) screenshots of login, dashboard, member list, member profile, booking calendar, new booking, payments, reports and expiry tracker | 0 JavaScript console errors; layout reviewed |
| Production stack | Gunicorn (DEBUG off) behind nginx 1.24 with TLS | Login 200; static files 200; HTTP→HTTPS 301; `/media/protected/…` 404; `/protected-media/` (internal) 404; member document served only after login via X-Accel-Redirect (`Cache-Control: private, no-store`); Secure, HttpOnly session cookie; CSP and X-Frame-Options present |
| nginx configs | `nginx -t` | Both configs (bare-metal and Docker) are valid |
| Deployment checklist | `manage.py check --deploy` with production settings | Only advisory HSTS subdomain/preload warnings (not applicable to a LAN IP), plus a weak-key warning caused by the development key |
| Docker Compose | `docker compose config` | Valid |
| Migrations | `makemigrations --check` | No pending changes |
| Member form in a real browser (Playwright) | Typed invalid CNIC, mobile, alternative number, name, email and future date of birth; tried to submit; then submitted bad data with JavaScript bypassed | CNIC auto-formatted; every field highlighted with its message; submission blocked and focus moved to the first error; server rejected the same data and highlighted the fields |
| Logo in a real browser (Playwright) and in PDFs (rendered with `pdftoppm`) | Sidebar (desktop), top bar (390 px phone), login page (desktop and phone), receipt, member profile and report print layouts saved as PDF; receipt, card and report PDFs rendered to images | Logo shown with its original colours and proportions everywhere; navy and gold theme unchanged; report print uses A4 landscape so wide tables are not clipped; favicon served as `image/png`; 0 JavaScript or HTTP errors |
| Phone/CNIC validation in a real browser (v1.3.0) | Playwright, typing key by key into Add Member and Edit Member, with JavaScript on **and** off: 11 invalid numbers × Mobile/Alternative/Emergency on each form, CNIC with a 14th digit, then a valid save and clearing the optional numbers | 140 checks, 0 failures: every invalid value kept exactly as typed, highlighted with its message and not saved; valid data saved; `check_member_contacts` afterwards: all records valid |
| Fresh install from GitHub (v1.3.0) | Clean clone of the branch into an empty folder and new database (`migrate`, `setup_system`, `seed_demo_data`) | Logo image loaded (190×193) on login, sidebar, phone top bar, member profile print, receipt print and report print; `/favicon.ico` and the logo file 200 `image/png`; 0 HTTP errors |
| Public bookings in a real browser (v1.4.0) | Playwright, Karachi time zone: Football Court created from the Facilities screen with *Members only* unticked and 0 h notice; booking form; non-member booking starting 5 minutes later; overlap attempt; member booking on the same court; members-only hall and 10-digit mobile with JavaScript off; payment, receipt and receipt PDF; bookings list filters; bookings, facility-wise and booking revenue reports; payments list | 25 checks, 0 failures, 0 JavaScript errors, 0 server errors |
| JavaScript error sweep | 30 main pages opened in Chromium, typing into each page's first text box | 0 JavaScript errors, 0 HTTP errors |

### Not verified (be aware)

* **Docker image build** could not be executed in the development sandbox, because its network proxy blocks
  Debian package mirrors inside build containers. The Dockerfile follows the standard pattern and the
  same software stack was verified directly, but run `docker compose up --build` once on the target
  server and check `docker compose logs web` before relying on it.
* `install_ubuntu.sh`, `firewall.sh` and the systemd units were written for Ubuntu 22.04/24.04 but were not
  executed end-to-end on a fresh server. Use the checklist in [02_DEPLOYMENT_LAN.md](02_DEPLOYMENT_LAN.md).
* Printing was checked as PDF and print-preview output, not on a physical card or receipt printer.

## Manual acceptance checklist (before go-live)

Run these on the real server, from **both** office PCs:

1. [ ] Sign in from PC 1 and PC 2 at the same time with different accounts.
2. [ ] A third device on the LAN gets "Access denied".
3. [ ] Register a member on PC 1; search for them on PC 2 immediately.
4. [ ] Record a partial payment on PC 2 (as a non-accounts user); finalise it on PC 1 (accounts); print the receipt.
5. [ ] Both PCs try to book the same hall and time; only one succeeds and the other sees a clear message.
6. [ ] Approve a pending booking; check the calendar on the other PC.
7. [ ] Renew a membership; check the history tab and the renewal due.
8. [ ] Issue a membership card, print it, and scan the QR code with a phone on the office Wi-Fi.
9. [ ] Register a visitor, print the pass, mark the exit.
10. [ ] Run three reports and export each to Excel, PDF and print.
11. [ ] Import the sample template with 3–5 legacy members; check that their IDs are preserved.
12. [ ] Create a manual backup; run the restore test into a scratch database.
13. [ ] Leave a session idle for 30 minutes; confirm you are signed out automatically.
14. [ ] Check the audit log shows all of the above.
