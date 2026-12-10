"""Member import from Excel/CSV: upload -> column mapping -> validation preview
-> approval -> import. Existing member records are never overwritten."""
import csv
import io
from datetime import date, datetime

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from audit import services as audit
from core.models import Counter
from core.validators import clean_pk_mobile, normalize_cnic
from members.models import Member
from memberships.models import MembershipCategory, MembershipPlan, MembershipRecord

# target field -> (label, required, aliases)
FIELDS = {
    "member_id": ("Member ID (existing official number)", False, ["member id", "membership no", "member no", "id", "membership number"]),
    "full_name": ("Full Name", True, ["name", "full name", "member name"]),
    "father_name": ("Father Name", False, ["father name", "father's name", "s/o", "father"]),
    "cnic": ("CNIC", False, ["cnic", "nic", "cnic no", "cnic number"]),
    "date_of_birth": ("Date of Birth", False, ["dob", "date of birth", "birth date"]),
    "gender": ("Gender (M/F/O)", False, ["gender", "sex"]),
    "mobile": ("Mobile Number", True, ["mobile", "phone", "cell", "contact", "mobile no", "mobile number"]),
    "alt_mobile": ("Alternative Contact", False, ["alternative contact", "alt mobile", "phone 2", "alternate"]),
    "email": ("Email", False, ["email", "e-mail", "email address"]),
    "address": ("Residential Address", False, ["address", "residential address"]),
    "designation": ("Designation", False, ["designation", "post"]),
    "department": ("Department", False, ["department", "dept"]),
    "organization": ("Organization", False, ["organization", "organisation", "office"]),
    "service_number": ("Service Number", False, ["service number", "service no", "personal no"]),
    "rank_grade": ("Rank / Grade", False, ["rank", "grade", "bps", "rank / grade"]),
    "category": ("Membership Category (name or code)", True, ["category", "membership category", "member category", "type"]),
    "plan": ("Membership Plan (name)", False, ["plan", "membership plan"]),
    "registration_date": ("Registration Date", False, ["registration date", "date of registration", "joining date", "joined"]),
    "membership_start": ("Membership Start", False, ["membership start", "start date"]),
    "membership_expiry": ("Membership Expiry", False, ["expiry", "expiry date", "membership expiry", "valid till", "valid upto"]),
    "status": ("Status (Active/Expired/Suspended/Cancelled)", False, ["status", "membership status"]),
    "emergency_contact_name": ("Emergency Contact Name", False, ["emergency contact", "emergency contact name"]),
    "emergency_contact_phone": ("Emergency Contact Phone", False, ["emergency phone", "emergency contact phone"]),
    "notes": ("Notes", False, ["notes", "remarks"]),
}


def read_file(f, name):
    name = name.lower()
    if name.endswith(".csv"):
        text = f.read().decode("utf-8-sig", errors="replace")
        reader = csv.reader(io.StringIO(text))
        rows = [r for r in reader]
    elif name.endswith(".xlsx"):
        from openpyxl import load_workbook
        wb = load_workbook(f, read_only=True, data_only=True)
        ws = wb.active
        rows = [[("" if c is None else c) for c in r] for r in ws.iter_rows(values_only=True)]
    else:
        raise ValidationError("Upload a .xlsx or .csv file.")
    rows = [r for r in rows if any(str(c).strip() for c in r)]
    if not rows:
        raise ValidationError("The file is empty.")
    headers = [str(h).strip() for h in rows[0]]
    if len(rows) > 5001:
        raise ValidationError("Maximum 5000 rows per import. Split the file.")
    data = [{headers[i]: r[i] if i < len(r) else "" for i in range(len(headers)) if headers[i]} for r in rows[1:]]
    return [h for h in headers if h], data


def auto_map(headers):
    mapping = {}
    norm = {h.lower().strip(): h for h in headers}
    for field, (label, _, aliases) in FIELDS.items():
        for a in [field.replace("_", " ")] + aliases + [label.lower()]:
            if a in norm and norm[a] not in mapping.values():
                mapping[field] = norm[a]
                break
    return mapping


def _parse_date(v):
    if v in (None, ""):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d %b %Y", "%d-%b-%Y", "%d %B %Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValidationError(f"Unrecognised date '{s}' (use YYYY-MM-DD or DD/MM/YYYY)")


STATUS_MAP = {"active": Member.ACTIVE, "expired": Member.EXPIRED, "suspended": Member.SUSPENDED,
              "cancelled": Member.CANCELLED, "canceled": Member.CANCELLED, "pending": Member.PENDING}


def _phone_cell(v):
    """Text of a phone cell. Excel stores a number typed as 03001234567 as the *number* 3001234567, dropping the
    leading zero; only for such numeric cells is that one zero put back. Text cells are validated exactly as typed."""
    if v in ("", None):
        return ""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        digits = str(int(v)) if float(v).is_integer() else str(v)
        return "0" + digits if len(digits) == 10 and digits.startswith("3") else digits
    return str(v)


def validate_row(raw, mapping, seen):
    errors = []
    out = {}

    def get(field):
        col = mapping.get(field)
        v = raw.get(col, "") if col else ""
        return v.strip() if isinstance(v, str) else v

    for field in FIELDS:
        v = get(field)
        try:
            if field in ("date_of_birth", "registration_date", "membership_start", "membership_expiry"):
                d = _parse_date(v)
                out[field] = d.isoformat() if d else ""
            elif field == "cnic":
                out[field] = normalize_cnic(str(v)) if v else ""
            elif field in ("mobile", "alt_mobile", "emergency_contact_phone"):
                # Same strict rule as the Add/Edit Member form: exactly 11 digits, 03XXXXXXXXX.
                out[field] = clean_pk_mobile(_phone_cell(v))
            elif field == "gender":
                g = str(v).strip().upper()[:1]
                out[field] = g if g in ("M", "F", "O") else ""
            elif field == "member_id":
                out[field] = str(v).strip().upper()
            else:
                out[field] = str(v).strip() if v is not None else ""
        except ValidationError as e:
            errors.append(f"{FIELDS[field][0]}: {' '.join(e.messages)}")
    for field, (label, required, _) in FIELDS.items():
        if required and not out.get(field):
            errors.append(f"{label} is required.")
    cat = None
    if out.get("category"):
        cat = MembershipCategory.objects.filter(name__iexact=out["category"]).first() or \
            MembershipCategory.objects.filter(code__iexact=out["category"]).first()
        if not cat:
            errors.append(f"Unknown membership category '{out['category']}'. Create it in Settings first.")
    if out.get("plan"):
        plan = MembershipPlan.objects.filter(name__iexact=out["plan"], **({"category": cat} if cat else {})).first()
        if not plan:
            errors.append(f"Unknown plan '{out['plan']}' for this category.")
    st = (out.get("status") or "active").lower()
    if st not in STATUS_MAP:
        errors.append(f"Unknown status '{out.get('status')}'.")
    if out.get("email") and "@" not in out["email"]:
        errors.append("Invalid email address.")

    dup = []
    if out.get("member_id"):
        if Member.objects.filter(member_id__iexact=out["member_id"]).exists():
            dup.append(f"Member ID {out['member_id']} already exists")
        if ("id", out["member_id"]) in seen:
            dup.append("Duplicate Member ID within file")
        seen.add(("id", out["member_id"]))
    if out.get("cnic"):
        if Member.objects.filter(cnic=out["cnic"]).exists():
            dup.append(f"CNIC {out['cnic']} already registered")
        if ("cnic", out["cnic"]) in seen:
            dup.append("Duplicate CNIC within file")
        seen.add(("cnic", out["cnic"]))
    if out.get("full_name") and out.get("mobile") and not out.get("cnic"):
        if Member.objects.filter(full_name__iexact=out["full_name"], mobile=out["mobile"]).exists():
            dup.append("A member with same name and mobile exists")
    return out, errors, dup


def validate_batch(batch):
    from .models import ImportRow
    _, data = read_file(batch.file.open("rb"), batch.original_name)
    batch.file.close()
    batch.rows.all().delete()
    seen = set()
    counts = {"VALID": 0, "INVALID": 0, "DUPLICATE": 0}
    objs = []
    for i, raw in enumerate(data, start=2):
        raw_s = {k: (v.isoformat() if isinstance(v, (date, datetime)) else v) for k, v in raw.items()}
        out, errors, dup = validate_row(raw, batch.column_mapping, seen)
        status = ImportRow.INVALID if errors else (ImportRow.DUPLICATE if dup else ImportRow.VALID)
        counts[status] += 1
        objs.append(ImportRow(batch=batch, row_number=i, raw=raw_s, data=out, errors=errors + dup, status=status,
                              include=status == ImportRow.VALID))
    ImportRow.objects.bulk_create(objs)
    batch.total_rows = len(objs)
    batch.valid_rows, batch.invalid_rows, batch.duplicate_rows = counts["VALID"], counts["INVALID"], counts["DUPLICATE"]
    batch.status = batch.VALIDATED
    batch.save()
    return batch


@transaction.atomic
def approve_batch(batch, user):
    from memberships.services import generate_member_id
    from .models import ImportRow
    batch = type(batch).objects.select_for_update().get(pk=batch.pk)
    if batch.status != batch.VALIDATED:
        raise ValidationError("Only validated imports can be approved.")
    imported = 0
    for row in batch.rows.filter(status=ImportRow.VALID, include=True):
        d = row.data
        # Re-check duplicates at approval time (data may have changed since validation)
        if (d.get("member_id") and Member.objects.filter(member_id__iexact=d["member_id"]).exists()) or \
                (d.get("cnic") and Member.objects.filter(cnic=d["cnic"]).exists()):
            row.status = ImportRow.DUPLICATE
            row.errors = row.errors + ["Became duplicate before approval"]
            row.save(update_fields=["status", "errors"])
            continue
        cat = MembershipCategory.objects.filter(name__iexact=d["category"]).first() or MembershipCategory.objects.get(code__iexact=d["category"])
        plan = MembershipPlan.objects.filter(name__iexact=d["plan"], category=cat).first() if d.get("plan") else None
        status = STATUS_MAP[(d.get("status") or "active").lower()]
        m = Member(
            member_id=d.get("member_id") or generate_member_id(), legacy_member_id=bool(d.get("member_id")),
            full_name=d["full_name"], father_name=d.get("father_name", ""), cnic=d.get("cnic", ""),
            date_of_birth=d.get("date_of_birth") or None, gender=d.get("gender", ""), mobile=d["mobile"],
            alt_mobile=d.get("alt_mobile", ""), email=d.get("email", ""), address=d.get("address", ""),
            designation=d.get("designation", ""), department=d.get("department", ""), organization=d.get("organization", ""),
            service_number=d.get("service_number", ""), rank_grade=d.get("rank_grade", ""), category=cat, plan=plan,
            registration_date=d.get("registration_date") or timezone.localdate(),
            membership_start=d.get("membership_start") or d.get("registration_date") or None,
            membership_expiry=d.get("membership_expiry") or None, status=status,
            emergency_contact_name=d.get("emergency_contact_name", ""), emergency_contact_phone=d.get("emergency_contact_phone", ""),
            notes=d.get("notes", ""), created_by=user)
        m.save()
        MembershipRecord.objects.create(member=m, action=MembershipRecord.MIGRATED, category=cat, plan=plan,
                                        plan_name=str(plan) if plan else "", start_date=m.membership_start,
                                        end_date=m.membership_expiry, new_status=status, performed_by=user,
                                        reason=f"Imported from {batch.original_name} (batch #{batch.pk}, row {row.row_number})")
        row.status = ImportRow.IMPORTED
        row.member = m
        row.save(update_fields=["status", "member"])
        imported += 1
    batch.rows.filter(status=ImportRow.VALID, include=False).update(status=ImportRow.SKIPPED)
    batch.status = batch.IMPORTED
    batch.imported_rows = imported
    batch.approved_by = user
    batch.approved_at = timezone.now()
    batch.save()
    audit.log("MEMBERS_IMPORTED", obj=batch, user=user, changes={"imported": imported, "file": batch.original_name})
    return batch


def template_workbook():
    from openpyxl import Workbook
    from openpyxl.comments import Comment
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = "Members"
    headers = [v[0] for v in FIELDS.values()]
    ws.append(headers)
    for i, (field, (label, req, _)) in enumerate(FIELDS.items(), start=1):
        c = ws.cell(row=1, column=i)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="0B1F3A" if req else "4B5D7A")
        if req:
            c.comment = Comment("Required", "CMIS")
        ws.column_dimensions[c.column_letter].width = max(16, len(label) + 2)
    ws.append(["KOC-00999", "Example Name (delete this row)", "Father Name", "42101-1234567-1", "1975-03-15", "M", "03001234567",
               "", "member@example.com", "House 1, Street 2, Karachi", "Director", "Engineering", "KDA", "", "BPS-19",
               "Regular Member", "", "2015-01-01", "2025-01-01", "2025-12-31", "Active", "", "", ""])
    info = wb.create_sheet("Instructions")
    lines = ["KDA Officers Club - Member Import Template", "",
             "Dark blue columns are required. Dates: YYYY-MM-DD or DD/MM/YYYY.",
             "Member ID: fill only to preserve an existing official member number; leave blank to auto-generate.",
             "Category must match an existing Membership Category name or code (Settings > Membership Categories).",
             "Status: Active, Expired, Suspended, Cancelled or Pending. Blank = Active.",
             "Existing members are never overwritten: duplicates (same Member ID or CNIC) are reported and skipped.",
             "Maximum 5000 rows per file."]
    for line in lines:
        info.append([line])
    info["A1"].font = Font(bold=True, size=13)
    info.column_dimensions["A"].width = 110
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
