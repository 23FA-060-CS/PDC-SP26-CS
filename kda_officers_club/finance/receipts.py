import io

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A5
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from core.models import ClubSettings

NAVY = colors.HexColor("#0B1F3A")
GOLD = colors.HexColor("#C9A54C")


def amount_in_words(n):
    ones = "Zero One Two Three Four Five Six Seven Eight Nine Ten Eleven Twelve Thirteen Fourteen Fifteen Sixteen Seventeen Eighteen Nineteen".split()
    tens = "_ _ Twenty Thirty Forty Fifty Sixty Seventy Eighty Ninety".split()

    def w(x):
        if x < 20:
            return ones[x]
        if x < 100:
            return tens[x // 10] + ("" if x % 10 == 0 else " " + ones[x % 10])
        if x < 1000:
            return ones[x // 100] + " Hundred" + ("" if x % 100 == 0 else " " + w(x % 100))
        for div, name in ((10**7, "Crore"), (10**5, "Lakh"), (1000, "Thousand")):
            if x >= div:
                return w(x // div) + f" {name}" + ("" if x % div == 0 else " " + w(x % div))
    whole = int(n)
    paisa = int(round((n - whole) * 100))
    s = w(whole)
    if paisa:
        s += f" and {w(paisa)} Paisa"
    return s + " Only"


def render_receipt_pdf(payment):
    cfg = ClubSettings.load()
    buf = io.BytesIO()
    W, H = A5
    c = canvas.Canvas(buf, pagesize=A5)
    c.setTitle(f"Receipt {payment.receipt_number}")
    c.setFillColor(NAVY)
    c.rect(0, H - 30 * mm, W, 30 * mm, fill=1, stroke=0)
    c.setFillColor(GOLD)
    c.rect(0, H - 31.2 * mm, W, 1.2 * mm, fill=1, stroke=0)
    x = 12 * mm
    if cfg.logo:
        try:
            c.drawImage(ImageReader(cfg.logo.path), 10 * mm, H - 26 * mm, 20 * mm, 20 * mm, preserveAspectRatio=True, mask="auto")
            x = 34 * mm
        except Exception:
            pass
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(x, H - 14 * mm, cfg.club_name.upper())
    c.setFont("Helvetica", 7.5)
    c.drawString(x, H - 19 * mm, (cfg.address or "").replace("\n", ", ")[:80])
    c.drawString(x, H - 23 * mm, " | ".join(v for v in [cfg.phone, cfg.email] if v)[:80])

    y = H - 42 * mm
    c.setFillColor(NAVY)
    c.setFont("Helvetica-Bold", 13)
    title = "PAYMENT RECEIPT"
    if payment.status == "REVERSED":
        title += " (REVERSED)"
    c.drawString(12 * mm, y, title)
    c.setFont("Helvetica", 8)
    c.drawRightString(W - 12 * mm, y + 1 * mm, f"Receipt No: {payment.receipt_number or 'PENDING'}")
    c.drawRightString(W - 12 * mm, y - 3.5 * mm, f"Transaction ID: {payment.transaction_id}")
    if cfg.receipt_header_note:
        c.setFont("Helvetica-Oblique", 7)
        c.drawString(12 * mm, y - 5 * mm, cfg.receipt_header_note[:90])

    rows = [
        ("Date", payment.payment_date.strftime("%d %B %Y")),
        ("Received from", f"{payment.member_name}"),
        ("Member ID", payment.member.member_id),
        ("Payment for", payment.category.name + (f" - {payment.due.description}" if payment.due_id else "")),
        ("Booking", payment.booking.reference if payment.booking_id else "-"),
        ("Payment method", payment.method.name + (f" (Ref: {payment.reference_number})" if payment.reference_number else "")),
        ("Remarks", (payment.remarks or "-").splitlines()[0][:70] if payment.remarks else "-"),
    ]
    y -= 14 * mm
    for label, val in rows:
        c.setFillColor(colors.HexColor("#6B7280"))
        c.setFont("Helvetica", 8)
        c.drawString(12 * mm, y, label)
        c.setFillColor(colors.black)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(45 * mm, y, str(val)[:60])
        c.setStrokeColor(colors.HexColor("#E5E7EB"))
        c.line(12 * mm, y - 2 * mm, W - 12 * mm, y - 2 * mm)
        y -= 8 * mm

    y -= 4 * mm
    c.setFillColor(colors.HexColor("#F5EBD3"))
    c.roundRect(12 * mm, y - 12 * mm, W - 24 * mm, 16 * mm, 2 * mm, fill=1, stroke=0)
    c.setFillColor(NAVY)
    c.setFont("Helvetica", 8)
    c.drawString(16 * mm, y - 1 * mm, "AMOUNT RECEIVED")
    c.setFont("Helvetica-Bold", 16)
    c.drawRightString(W - 16 * mm, y - 6 * mm, f"{cfg.currency} {payment.amount:,.2f}")
    c.setFont("Helvetica-Oblique", 7)
    c.drawString(16 * mm, y - 9.5 * mm, f"{cfg.currency} {amount_in_words(payment.amount)}"[:95])

    refunded = payment.refunded_amount
    if refunded:
        y -= 18 * mm
        c.setFillColor(colors.HexColor("#B91C1C"))
        c.setFont("Helvetica-Bold", 8)
        c.drawString(12 * mm, y, f"Refunded: {cfg.currency} {refunded:,.2f}   Net: {cfg.currency} {payment.net_amount:,.2f}")

    c.setFillColor(colors.black)
    c.setFont("Helvetica", 7.5)
    c.drawString(12 * mm, 30 * mm, f"Recorded by: {payment.recorded_by.display_name}")
    if payment.finalized_by:
        c.drawString(12 * mm, 26 * mm, f"Finalised by: {payment.finalized_by.display_name} on "
                                       f"{timezone.localtime(payment.finalized_at):%d %b %Y %H:%M}")
    c.line(W - 60 * mm, 28 * mm, W - 12 * mm, 28 * mm)
    c.drawCentredString(W - 36 * mm, 24.5 * mm, "Authorised Signature")
    c.setFillColor(colors.HexColor("#6B7280"))
    c.setFont("Helvetica-Oblique", 6.5)
    c.drawCentredString(W / 2, 12 * mm, (cfg.receipt_footer or "")[:110])
    c.drawCentredString(W / 2, 8 * mm, f"Printed {timezone.localtime():%d %b %Y %H:%M}")
    if payment.status == "REVERSED":
        c.saveState()
        c.translate(W / 2, H / 2)
        c.rotate(35)
        c.setFillColor(colors.Color(0.8, 0.1, 0.1, alpha=0.25))
        c.setFont("Helvetica-Bold", 50)
        c.drawCentredString(0, 0, "REVERSED")
        c.restoreState()
    c.showPage()
    c.save()
    return buf.getvalue()
