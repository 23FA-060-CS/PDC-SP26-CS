# User Manual – Club Staff

Open the bookmarked address (for example `https://192.168.1.10`) in Chrome, Edge or Firefox on an authorised
office computer.

## Signing in and out

* Enter your username and password. Click the eye icon to show or hide the password.
* After 5 wrong attempts the account is locked for 15 minutes. Ask the administrator if you have forgotten your password.
* On your first sign-in, or after a password reset, you must choose a new password (at least 10 characters,
  not common, not only numbers).
* You are signed out automatically after 30 minutes without activity. Always use **Sign out** (top-right
  menu) before leaving the computer.

You only see the menus and buttons your role allows. The server also checks every action.

## Screen layout

* **Sidebar**: Dashboard, Members, Memberships, Bookings, Payments, Facilities, Visitors, Reports, Staff
  Management, Notifications, Audit Logs, Settings.
* **Top bar**: global search (press `/` to jump to it), the notifications bell, and your name and role
  (profile, change password, sign out).
* **Dashboard**: live figures (members, expiries, bookings, revenue, outstanding dues), charts and lists of
  recent registrations, upcoming expiries, pending applications, recent payments, upcoming bookings and
  recent activity. The quick-action buttons open the most common forms.

## Global search

Type a member ID, name, CNIC, phone number, booking reference, receipt number or transaction ID.
If exactly one record matches, it opens directly; otherwise results are grouped by members, bookings, payments and visitors.

## Members

**Register a member:** *Members → Add member*. Fill in the sections (personal, contact, professional,
membership, emergency contact). The same rules apply when you **edit** a member:

| Field | Rule | Example |
|---|---|---|
| Full name (required) | Letters, spaces, hyphens and apostrophes only; no numbers or symbols | `Muhammad Ali Khan`, `D'Souza` |
| CNIC (optional) | Exactly 13 digits. Type them with or without dashes; the dashes are added automatically. Each CNIC can belong to only one member | `42101-1234567-1` |
| Mobile (required) | Exactly 11 digits (0–9) starting with `03`; no spaces, dashes, letters or `+92`. Too few or too many digits are rejected, never shortened | `03001234567` |
| Alternative / emergency contact (optional) | Same format as mobile | `03211234567` |
| Email (optional) | A valid email address | `name@example.com` |
| Date of birth | Cannot be in the future | |
| Registration date | Cannot be in the future, unless an administrator has allowed it in Settings | |

Mistakes are shown in red below the field as you type, and the form cannot be submitted until they are
fixed. The server checks the same rules again, so they apply even if the browser's checks are bypassed.
Extra digits are never cut off: if you type or paste 12 digits, all 12 stay in the box and you are told to
correct the number. The member import applies the same phone rule.

* If your role can approve applications, you can tick **Approve and activate immediately** and choose
  the start date. Otherwise the member is saved as a **pending application**.
* Tick **Create fee dues** to raise the plan's registration and membership fees as dues.
* Member IDs are generated automatically (for example `KOC-00042`). An *existing official member ID* can be
  entered only by staff with import rights, when migrating old records.

**Member profile tabs:**

| Tab | Contents |
|---|---|
| Overview | Personal, contact and professional details |
| Membership & History | Status, plan, dates, actions (renew, suspend, reinstate, cancel), complete history |
| Payments & Dues | Outstanding dues and every payment, with receipts |
| Bookings | All of the member's bookings |
| Family & Dependents | Spouse and children; add or remove |
| Documents | Upload, view or download CNIC copies, forms and similar (PDF, images, Office files) |
| Membership Card | Issue or reissue the card and download the printable PDF |
| Activity | Audit trail for this member |

**Print profile** gives a printer-friendly page. **Archive** (managers) hides a member from normal lists
without deleting any history. **Restore** brings the member back.

**Member list:** filter by category, status and expiry range; sort by clicking column headers; export
to Excel, CSV or PDF. Tick *Show archived members* to include archived records.

## Memberships

* **Overview**: counts by status and category.
* **Applications**: approve (fees are created) or reject (a reason is required).
* **Expiry tracker**: members whose membership expires within 30, 15 or 7 days, or has already expired.
  A lapsed member shows as **Expired**, but the system **never suspends or cancels automatically**.
  Staff decide what to do.
* **Renew**: from the member profile. The new period starts the day after the current expiry, or today
  if the membership has already lapsed. The renewal fee due is created automatically. You may change the plan.
* **Suspend / Reinstate / Cancel**: a reason is always required and every change is kept in history.

## Payments

1. *Payments → Record payment*, or **Record payment** on a member profile.
2. Type the member ID or name and pick the member. Their outstanding dues load automatically.
3. Choose the due being paid (optional), the payment type and method, and the amount. Cheque and bank
   transfer payments need a reference number.
4. Partial payments are allowed only where the payment type permits them; registration fees must be paid in full.
   You cannot pay more than the outstanding balance.
5. **Finalise now and issue receipt** is shown only to accounts staff. Other staff save the payment as
   **Pending**, and accounts staff finalise it later from *Payments → (payment) → Finalise*.
6. The receipt opens after finalisation: **Print** or **Download PDF**.

Pressing *Save* twice, or reloading the page, never records a payment twice.

**Corrections:** finalised payments are never edited. Accounts staff use:

* **Reverse**: the whole payment is voided (for example a bounced cheque). A reason is required.
* **Refund**: a full or partial money-back. A reason is required.
* **Correction note**: adds an explanatory note.

All of these appear under *Refunds & Adjustments* and in the audit log.

## Bookings

1. *Bookings → New booking*. Choose the facility, then who the booking is for, then the date, start and end time
   (and an end date for multi-day guest-room stays), number of guests and event type.
   * **Member**: type the Member ID or name. The contact number defaults to the member's mobile.
   * **Non-member** (walk-in / general public): only for facilities that accept non-members, such as the
     Football Court and Tennis Court. **Customer name** and **contact mobile** are required. The mobile must be
     exactly 11 digits starting with `03`, e.g. `03211234567`. For members-only facilities (banquet halls, guest
     rooms, conference rooms and so on) the Non-member button is disabled, and the server refuses such a booking.
   * Facilities with no minimum notice (both courts) can be booked for **today or right now**, as long as the slot
     is free. A start time in the past is still refused.
2. The **Live availability** panel checks the slot as you type. It shows conflicts, rule problems
   (hours, notice, capacity, maintenance) and the calculated charge.
3. **Double bookings are impossible**: overlapping confirmed bookings, including the facility's
   setup and cleanup buffer, are refused even if two people book at the same moment.
4. Rule problems (outside hours, short notice and so on) can be overridden **only by an authorised manager,
   with a written reason**, which is stored with the booking.
5. Facilities that need approval create a **Pending** booking. Managers approve or reject it under *Pending Approval*.
6. A booking charge due is created automatically. Record advance or full payment in **Payments**, or from the
   booking page. For a non-member booking, always start the payment from the booking page (**Record advance**).
   The payment form then shows the customer instead of a Member ID box, and the receipt reads
   "Received from *name* (Non-member, *mobile*)".
7. Non-member bookings are marked with a **Non-member** badge everywhere: booking list (with a *Customer* filter),
   booking page, confirmation, calendar, search, payments and dues. In reports, the booking reports have a
   *Customer Type* column, the facility-wise report counts member and non-member bookings, and the booking revenue
   report splits collections *From Members* / *From Non-members*.
8. **Calendar**: day, week and month views, filtered by facility and status.
9. **Cancel** (a reason is required) frees the slot. Any unpaid balance of the booking due is waived;
   money already paid stays recorded and must be refunded through Payments if the club's policy allows it.

## Facilities

Lists each facility with its status, capacity, tariff and hours. Managers add or edit facilities and
schedule **maintenance**. Maintenance that blocks bookings prevents new bookings in that period.

## Visitors

* **Register visitor**: name, phone, CNIC (if required by settings), member being visited, purpose and vehicle.
  A pass number is issued; click **Print pass**.
* Click **Mark exit** when the visitor leaves.
* A visitor who comes again is recognised by CNIC, or by name and phone, so their history is kept together.
* **Member check-in** records member visits, with accompanying guests.

## Reports

*Reports* lists the reports available to your role: membership, financial, booking and visitor reports.
Choose filters (date presets, category, facility and so on), click **Run**, then **Export** (Excel, CSV,
PDF) or **Print**. Exports are recorded in the audit log.

## Notifications

The bell shows unread alerts relevant to your role: expiring memberships (30/15/7 days), expired
memberships, pending applications, bookings awaiting approval, upcoming bookings, overdue dues and backup
failures. Click an alert to open the record. **Mark all read** clears the counter.
