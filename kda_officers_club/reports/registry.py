"""Report definitions. Each report returns a dict with title, headers, rows,
optional totals and an optional chart. All data comes from the live database."""
import calendar
from collections import OrderedDict, defaultdict
from datetime import date, time, timedelta
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate, TruncMonth
from django.utils import timezone

from bookings.forms import combine
from bookings.models import Booking
from finance.models import Due, Payment, PaymentAdjustment
from finance.services import outstanding_dues_queryset
from members.models import Member
from memberships.models import MembershipCategory, MembershipRecord
from core.utils import mask_cnic
from visitors.models import Visit

Z = Decimal("0")
REPORTS = OrderedDict()


def report(slug, title, section, caps, filters=("date",), description=""):
    def deco(fn):
        REPORTS[slug] = {"slug": slug, "title": title, "section": section, "caps": caps, "filters": filters,
                         "fn": fn, "description": description}
        return fn
    return deco


def _members_rows(qs):
    return [[m.member_id, m.full_name, m.category.name, m.plan.name if m.plan else "", m.mobile, m.registration_date,
             m.membership_expiry or "Lifetime", m.effective_status_label] for m in qs.select_related("category", "plan")]


MEMBER_HEADERS = ["Member ID", "Name", "Category", "Plan", "Mobile", "Registered", "Expiry", "Status"]


def _cat_filter(qs, f, field="category"):
    if f.get("category"):
        qs = qs.filter(**{field + "_id": f["category"]})
    return qs


# ---------------------------------------------------------------- Membership
@report("all-members", "All Members", "Membership", ["view_reports"], ("category", "status"))
def all_members(f):
    qs = _cat_filter(Member.objects.not_archived(), f)
    if f.get("status"):
        qs = qs.with_effective_status(f["status"])
    return {"headers": MEMBER_HEADERS, "rows": _members_rows(qs.order_by("member_id"))}


@report("active-members", "Active Members", "Membership", ["view_reports"], ("category",))
def active_members(f):
    return {"headers": MEMBER_HEADERS, "rows": _members_rows(_cat_filter(Member.objects.not_archived().effective_active(), f).order_by("member_id"))}


@report("expired-members", "Expired Members", "Membership", ["view_reports"], ("category",))
def expired_members(f):
    return {"headers": MEMBER_HEADERS, "rows": _members_rows(_cat_filter(Member.objects.not_archived().effective_expired(), f).order_by("membership_expiry"))}


@report("suspended-members", "Suspended Members", "Membership", ["view_reports"], ("category",))
def suspended_members(f):
    return {"headers": MEMBER_HEADERS, "rows": _members_rows(_cat_filter(Member.objects.not_archived().filter(status=Member.SUSPENDED), f))}


@report("new-registrations", "New Registrations", "Membership", ["view_reports"], ("date", "category"))
def new_registrations(f):
    qs = _cat_filter(Member.objects.filter(registration_date__gte=f["date_from"], registration_date__lte=f["date_to"]), f)
    rows = _members_rows(qs.order_by("registration_date"))
    return {"headers": MEMBER_HEADERS, "rows": rows, "totals": ["Total", len(rows), "", "", "", "", "", ""]}


@report("renewals", "Membership Renewals", "Membership", ["view_reports"], ("date",))
def renewals(f):
    qs = MembershipRecord.objects.filter(action=MembershipRecord.RENEWED, created_at__date__gte=f["date_from"],
                                         created_at__date__lte=f["date_to"]).select_related("member", "performed_by")
    rows = [[r.created_at, r.member.member_id, r.member.full_name, r.plan_name, r.previous_expiry or "", r.start_date,
             r.end_date or "Lifetime", r.fee_amount, r.performed_by.display_name if r.performed_by else ""] for r in qs]
    total = sum((r[7] for r in rows), Z)
    return {"headers": ["Date", "Member ID", "Name", "Plan", "Previous Expiry", "New Start", "New Expiry", "Fee", "By"],
            "rows": rows, "totals": ["Total", len(rows), "", "", "", "", "", total, ""]}


@report("category-distribution", "Membership Category Distribution", "Membership", ["view_reports"], ())
def category_distribution(f):
    today = timezone.localdate()
    rows = []
    for c in MembershipCategory.objects.all():
        base = Member.objects.not_archived().filter(category=c)
        rows.append([c.name, base.count(), base.effective_active(today).count(), base.effective_expired(today).count(),
                     base.filter(status=Member.SUSPENDED).count(), base.filter(status=Member.PENDING).count()])
    tot = ["Total"] + [sum(r[i] for r in rows) for i in range(1, 6)]
    return {"headers": ["Category", "Total", "Active", "Expired", "Suspended", "Pending"], "rows": rows, "totals": tot,
            "chart": {"type": "doughnut", "labels": [r[0] for r in rows], "data": [r[1] for r in rows]}}


@report("upcoming-expirations", "Upcoming Expirations", "Membership", ["view_reports"], ("days", "category"))
def upcoming_expirations(f):
    qs = _cat_filter(Member.objects.not_archived().expiring_within(f["days"]), f).order_by("membership_expiry")
    today = timezone.localdate()
    rows = [[m.member_id, m.full_name, m.category.name, m.mobile, m.membership_expiry, (m.membership_expiry - today).days]
            for m in qs.select_related("category")]
    return {"headers": ["Member ID", "Name", "Category", "Mobile", "Expiry", "Days Left"], "rows": rows}


# ---------------------------------------------------------------- Financial
def _payments(f):
    return Payment.objects.filter(status__in=Payment.COUNTED_STATUSES, payment_date__gte=f["date_from"],
                                  payment_date__lte=f["date_to"]).select_related("member", "category", "method", "recorded_by")


@report("daily-collections", "Daily Collections", "Financial", ["view_financial_reports"], ("date",))
def daily_collections(f):
    qs = _payments(f).order_by("payment_date", "receipt_number")
    rows = [[p.payment_date, p.receipt_number, p.transaction_id, p.payer_ref, p.member_name, p.category.name, p.method.name,
             p.amount, p.recorded_by.display_name] for p in qs]
    total = sum((r[7] for r in rows), Z)
    by_method = qs.values("method__name").annotate(s=Sum("amount")).order_by("-s")
    refunds = PaymentAdjustment.objects.filter(adjustment_type="REFUND", adjustment_date__gte=f["date_from"],
                                               adjustment_date__lte=f["date_to"]).aggregate(s=Sum("amount"))["s"] or Z
    summary = [(r["method__name"], r["s"]) for r in by_method] + [("Refunds paid out", -refunds), ("Net collection", total - refunds)]
    return {"headers": ["Date", "Receipt", "Transaction", "Member ID", "Member", "Category", "Method", "Amount", "Recorded By"],
            "rows": rows, "totals": ["Total", "", "", "", f"{len(rows)} receipts", "", "", total, ""], "summary": summary}


@report("monthly-collections", "Monthly Collections", "Financial", ["view_financial_reports"], ("date",))
def monthly_collections(f):
    qs = _payments(f)
    by_day = defaultdict(lambda: defaultdict(lambda: Z))
    methods = set()
    for p in qs:
        by_day[p.payment_date][p.method.name] += p.amount
        methods.add(p.method.name)
    methods = sorted(methods)
    rows = []
    d = f["date_from"]
    while d <= f["date_to"]:
        vals = [by_day[d][m] for m in methods]
        rows.append([d] + vals + [sum(vals, Z)])
        d += timedelta(days=1)
    totals = ["Total"] + [sum((r[i + 1] for r in rows), Z) for i in range(len(methods))] + [sum((r[-1] for r in rows), Z)]
    return {"headers": ["Date"] + methods + ["Total"], "rows": rows, "totals": totals,
            "chart": {"type": "bar", "labels": [r[0].strftime("%d %b") for r in rows], "data": [float(r[-1]) for r in rows]}}


@report("annual-revenue", "Annual Revenue", "Financial", ["view_financial_reports"], ("year",))
def annual_revenue(f):
    y = f["year"]
    rows = []
    for m in range(1, 13):
        start, end = date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])
        cats = Payment.objects.filter(status__in=Payment.COUNTED_STATUSES, payment_date__gte=start, payment_date__lte=end)
        gross = cats.aggregate(s=Sum("amount"))["s"] or Z
        membership = cats.filter(category__code__in=["REGISTRATION", "MEMBERSHIP", "RENEWAL", "MONTHLY"]).aggregate(s=Sum("amount"))["s"] or Z
        booking = cats.filter(category__code__in=["BOOKING", "EVENT", "FACILITY"]).aggregate(s=Sum("amount"))["s"] or Z
        refunds = PaymentAdjustment.objects.filter(adjustment_type="REFUND", adjustment_date__gte=start, adjustment_date__lte=end).aggregate(s=Sum("amount"))["s"] or Z
        rows.append([start.strftime("%B"), membership, booking, gross - membership - booking, gross, refunds, gross - refunds])
    totals = ["Total"] + [sum((r[i] for r in rows), Z) for i in range(1, 7)]
    return {"headers": ["Month", "Membership", "Bookings/Events", "Other", "Gross", "Refunds", "Net"], "rows": rows, "totals": totals,
            "chart": {"type": "bar", "labels": [r[0][:3] for r in rows], "data": [float(r[6]) for r in rows]}}


@report("payment-history", "Payment History", "Financial", ["view_financial_reports"], ("date", "member"))
def payment_history(f):
    qs = Payment.objects.filter(payment_date__gte=f["date_from"], payment_date__lte=f["date_to"]).exclude(status=Payment.CANCELLED) \
        .select_related("member", "category", "method")
    if f.get("member"):
        qs = qs.filter(member__member_id__iexact=f["member"])
    rows = [[p.payment_date, p.transaction_id, p.receipt_number or "", p.payer_ref, p.member_name, p.category.name,
             p.method.name, p.amount, p.get_status_display()] for p in qs.order_by("payment_date")]
    return {"headers": ["Date", "Transaction", "Receipt", "Member ID", "Member", "Category", "Method", "Amount", "Status"], "rows": rows}


@report("outstanding-dues", "Outstanding Dues", "Financial", ["view_financial_reports"], ("category_pay",))
def outstanding_dues(f):
    qs = outstanding_dues_queryset().select_related("member", "category", "booking").order_by("due_date")
    if f.get("category_pay"):
        qs = qs.filter(category_id=f["category_pay"])
    today = timezone.localdate()
    rows = [[d.reference, d.payer_ref, d.payer_name, d.member.mobile if d.member_id else d.booking.contact_number,
             d.category.name, d.description, d.due_date,
             (today - d.due_date).days, d.amount, d.paid_sql - d.refunded_sql, d.balance_sql] for d in qs]
    totals = ["Total", f"{len(rows)} dues", "", "", "", "", "", "", sum((r[8] for r in rows), Z), sum((r[9] for r in rows), Z), sum((r[10] for r in rows), Z)]
    return {"headers": ["Due Ref", "Member ID", "Member / Customer", "Mobile", "Category", "Description", "Due Date", "Days", "Amount", "Paid", "Balance"],
            "rows": rows, "totals": totals}


@report("booking-revenue", "Booking Revenue", "Financial", ["view_financial_reports"], ("date",))
def booking_revenue(f):
    rows = []
    qs = Payment.objects.filter(status__in=Payment.COUNTED_STATUSES, payment_date__gte=f["date_from"], payment_date__lte=f["date_to"],
                                booking__isnull=False).values("booking__facility__name").annotate(s=Sum("amount"), n=Count("booking", distinct=True))
    for r in qs.order_by("-s"):
        refunds = PaymentAdjustment.objects.filter(adjustment_type="REFUND", payment__booking__facility__name=r["booking__facility__name"],
                                                   adjustment_date__gte=f["date_from"], adjustment_date__lte=f["date_to"]).aggregate(s=Sum("amount"))["s"] or Z
        by_type = dict(Payment.objects.filter(status__in=Payment.COUNTED_STATUSES, payment_date__gte=f["date_from"],
                                              payment_date__lte=f["date_to"], booking__facility__name=r["booking__facility__name"])
                       .values_list("booking__customer_type").annotate(s=Sum("amount")))
        rows.append([r["booking__facility__name"], r["n"], by_type.get(Booking.MEMBER, Z), by_type.get(Booking.NON_MEMBER, Z),
                     r["s"], refunds, r["s"] - refunds])
    totals = ["Total", sum(r[1] for r in rows)] + [sum((r[i] for r in rows), Z) for i in range(2, 7)]
    return {"headers": ["Facility", "Bookings Paid", "From Members", "From Non-members", "Collected", "Refunded", "Net"],
            "rows": rows, "totals": totals,
            "chart": {"type": "bar", "labels": [r[0] for r in rows], "data": [float(r[6]) for r in rows]}}


@report("refunds-adjustments", "Refunds and Adjustments", "Financial", ["view_financial_reports"], ("date",))
def refunds_adjustments(f):
    qs = PaymentAdjustment.objects.filter(adjustment_date__gte=f["date_from"], adjustment_date__lte=f["date_to"]) \
        .select_related("payment", "payment__member", "performed_by")
    rows = [[a.adjustment_date, a.reference, a.get_adjustment_type_display(), a.payment.transaction_id, a.payment.receipt_number or "",
             a.payment.payer_ref, a.payment.member_name, a.amount, a.reason, a.performed_by.display_name] for a in qs]
    return {"headers": ["Date", "Adjustment", "Type", "Transaction", "Receipt", "Member ID", "Member", "Amount", "Reason", "By"], "rows": rows}


# ---------------------------------------------------------------- Bookings
def _bookings(f, statuses=None):
    qs = Booking.objects.filter(start__lte=combine(f["date_to"], time.max), end__gte=combine(f["date_from"], time.min)) \
        .select_related("facility", "member")
    if statuses:
        qs = qs.filter(status__in=statuses)
    if f.get("facility"):
        qs = qs.filter(facility_id=f["facility"])
    return qs.order_by("start")


BOOKING_HEADERS = ["Reference", "Facility", "Customer Type", "Member ID", "Member / Customer", "Contact", "Start", "End",
                   "Guests", "Event", "Charges", "Paid", "Status"]


def _booking_rows(qs):
    return [[b.reference, b.facility.name, b.get_customer_type_display(), b.member.member_id if b.member_id else "",
             b.customer_display, b.contact_number, b.start, b.end, b.guests, b.event_type,
             b.charges, b.paid_amount, b.get_status_display()] for b in qs]


@report("bookings", "Bookings (Daily / Weekly / Monthly)", "Bookings", ["view_reports", "view_bookings"], ("date", "facility"),
        "Use the Today / This week / This month presets for daily, weekly and monthly booking reports.")
def bookings_report(f):
    rows = _booking_rows(_bookings(f))
    members = sum(1 for r in rows if r[2] == "Member")
    return {"headers": BOOKING_HEADERS, "rows": rows,
            "totals": ["Total", f"{len(rows)} bookings", f"{members} member / {len(rows) - members} non-member", "", "", "", "",
                       "", "", "", sum((r[10] for r in rows), Z), sum((r[11] for r in rows), Z), ""]}


@report("facility-bookings", "Facility-wise Bookings", "Bookings", ["view_reports", "view_bookings"], ("date",))
def facility_bookings(f):
    qs = _bookings(f)
    agg = OrderedDict()
    for b in qs:
        a = agg.setdefault(b.facility.name, {"n": 0, "mem": 0, "non": 0, "conf": 0, "pend": 0, "canc": 0, "hours": 0, "charges": Z})
        a["n"] += 1
        a["mem" if b.is_member_booking else "non"] += 1
        a["conf"] += b.status in (Booking.CONFIRMED, Booking.COMPLETED)
        a["pend"] += b.status == Booking.PENDING
        a["canc"] += b.status in (Booking.CANCELLED, Booking.REJECTED)
        if b.status in (Booking.CONFIRMED, Booking.COMPLETED):
            a["hours"] += b.duration_hours
            a["charges"] += b.charges
    rows = [[k, v["n"], v["mem"], v["non"], v["conf"], v["pend"], v["canc"], round(v["hours"], 1), v["charges"]] for k, v in agg.items()]
    return {"headers": ["Facility", "Total", "Member", "Non-member", "Confirmed/Completed", "Pending", "Cancelled/Rejected",
                        "Booked Hours", "Charges"], "rows": rows,
            "chart": {"type": "bar", "labels": [r[0] for r in rows], "data": [r[4] for r in rows]}}


@report("booking-cancellations", "Booking Cancellations", "Bookings", ["view_reports", "view_bookings"], ("date", "facility"))
def booking_cancellations(f):
    qs = _bookings(f, [Booking.CANCELLED, Booking.REJECTED]).select_related("decided_by")
    rows = [[b.reference, b.facility.name, b.get_customer_type_display(), b.member.member_id if b.member_id else "",
             b.customer_display, b.start, b.get_status_display(),
             b.decision_reason, b.decided_by.display_name if b.decided_by else "", b.decided_at or "", b.paid_amount] for b in qs]
    return {"headers": ["Reference", "Facility", "Customer Type", "Member ID", "Member / Customer", "Booking Start", "Status", "Reason",
                        "By", "When", "Paid (refund?)"], "rows": rows}


@report("member-bookings", "Member-wise Booking History", "Bookings", ["view_reports", "view_bookings"], ("member", "date"))
def member_bookings(f):
    qs = _bookings(f).filter(customer_type=Booking.MEMBER)     # member-wise: non-member bookings have no member
    if f.get("member"):
        qs = qs.filter(member__member_id__iexact=f["member"])
    else:
        qs = qs.order_by("member__member_id", "start")
    return {"headers": BOOKING_HEADERS, "rows": _booking_rows(qs)}


# ---------------------------------------------------------------- Visitors
@report("daily-visitors", "Daily Visitors", "Visitors", ["view_visitors"], ("date",))
def daily_visitors(f):
    qs = Visit.objects.filter(entry_at__date__gte=f["date_from"], entry_at__date__lte=f["date_to"]).select_related("visitor", "visiting_member")
    rows = [[v.pass_number, v.visitor.full_name, v.visitor.phone, v.visiting_member.member_id if v.visiting_member else "",
             v.purpose, v.entry_at, v.exit_at or "Inside"] for v in qs.order_by("entry_at")]
    return {"headers": ["Pass", "Visitor", "Phone", "Visiting Member", "Purpose", "Entry", "Exit"], "rows": rows}


@report("monthly-visitors", "Monthly Visitors", "Visitors", ["view_visitors"], ("date",))
def monthly_visitors(f):
    counts = dict(Visit.objects.filter(entry_at__date__gte=f["date_from"], entry_at__date__lte=f["date_to"])
                  .annotate(d=TruncDate("entry_at")).values("d").annotate(n=Count("id")).values_list("d", "n"))
    rows = []
    d = f["date_from"]
    while d <= f["date_to"]:
        rows.append([d, counts.get(d, 0)])
        d += timedelta(days=1)
    return {"headers": ["Date", "Visitors"], "rows": rows, "totals": ["Total", sum(r[1] for r in rows)],
            "chart": {"type": "bar", "labels": [r[0].strftime("%d %b") for r in rows], "data": [r[1] for r in rows]}}


@report("visitor-history", "Visitor History", "Visitors", ["view_visitors"], ("date",))
def visitor_history(f):
    qs = Visit.objects.filter(entry_at__date__gte=f["date_from"], entry_at__date__lte=f["date_to"]).select_related("visitor", "visiting_member", "recorded_by")
    rows = [[v.entry_at, v.pass_number, v.visitor.full_name, v.visitor.phone,
             v.visitor.cnic if f["_user"].has_perm("core.view_sensitive") else mask_cnic(v.visitor.cnic),
             f"{v.visiting_member.member_id} - {v.visiting_member.full_name}" if v.visiting_member else "", v.purpose,
             v.exit_at or "", v.recorded_by.display_name if v.recorded_by else ""] for v in qs.order_by("-entry_at")]
    return {"headers": ["Entry", "Pass", "Visitor", "Phone", "CNIC", "Visiting", "Purpose", "Exit", "Recorded By"], "rows": rows}
