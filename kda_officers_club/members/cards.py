"""Membership card generation (CR80 card size, PDF via ReportLab) with QR verification."""
import io
import secrets

import qrcode
from django.db import transaction
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from audit import services as audit
from core.models import ClubSettings, Counter

from .models import MembershipCard

CARD_W, CARD_H = 85.6 * mm, 54 * mm
NAVY = colors.HexColor("#0B1F3A")


@transaction.atomic
def issue_card(member, user, reason=""):
    previous = list(member.cards.filter(is_active=True))
    member.cards.filter(is_active=True).update(is_active=False)
    n = Counter.next("card_number")
    card = MembershipCard.objects.create(
        member=member, card_number=f"{member.member_id}-C{n:05d}", token=secrets.token_urlsafe(24),
        issued_by=user, valid_until=member.membership_expiry, reissue_reason=reason)
    audit.log("CARD_REISSUED" if previous else "CARD_ISSUED", obj=member, user=user,
              changes={"card": card.card_number, "superseded": [c.card_number for c in previous]}, message=reason)
    return card


def qr_image(data):
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=8, border=1)
    q.add_data(data)
    q.make(fit=True)
    img = q.make_image(fill_color="#0B1F3A", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf


def render_card_pdf(card, verify_url):
    cfg = ClubSettings.load()
    member = card.member
    accent = colors.HexColor(cfg.card_accent_color or "#C9A54C")
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(CARD_W, CARD_H))
    c.setTitle(f"Membership Card {card.card_number}")

    # ---------- Front
    c.setFillColor(colors.white)
    c.rect(0, 0, CARD_W, CARD_H, fill=1, stroke=0)
    c.setFillColor(NAVY)
    c.rect(0, CARD_H - 14 * mm, CARD_W, 14 * mm, fill=1, stroke=0)
    c.setFillColor(accent)
    c.rect(0, CARD_H - 15 * mm, CARD_W, 1 * mm, fill=1, stroke=0)
    c.rect(0, 0, CARD_W, 2.2 * mm, fill=1, stroke=0)
    x_text = 4 * mm
    if cfg.logo:
        try:
            c.drawImage(ImageReader(cfg.logo.path), 3 * mm, CARD_H - 12.5 * mm, 11 * mm, 11 * mm,
                        preserveAspectRatio=True, mask="auto")
            x_text = 16 * mm
        except Exception:
            pass
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 10.5)
    c.drawString(x_text, CARD_H - 7 * mm, cfg.club_name.upper()[:34])
    c.setFillColor(accent)
    c.setFont("Helvetica-Bold", 6.5)
    c.drawString(x_text, CARD_H - 11 * mm, cfg.card_title.upper())

    # Photo
    px, py, pw, ph = 4 * mm, 6 * mm, 20 * mm, 25 * mm
    c.setStrokeColor(accent)
    c.setLineWidth(0.8)
    if member.photo:
        try:
            c.drawImage(ImageReader(member.photo.path), px, py, pw, ph, preserveAspectRatio=True, anchor="c")
        except Exception:
            pass
    else:
        c.setFillColor(colors.HexColor("#E8ECF3"))
        c.rect(px, py, pw, ph, fill=1, stroke=0)
        c.setFillColor(NAVY)
        c.setFont("Helvetica-Bold", 16)
        c.drawCentredString(px + pw / 2, py + ph / 2 - 3 * mm, member.initials)
    c.rect(px, py, pw, ph, fill=0, stroke=1)

    # Details
    tx = 27 * mm
    c.setFillColor(NAVY)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(tx, 31 * mm, member.full_name[:30])
    rows = [("Member ID", member.member_id), ("Category", member.category.name[:24]),
            ("Issued", timezone.localtime(card.issued_at).strftime("%d %b %Y")),
            ("Valid until", member.membership_expiry.strftime("%d %b %Y") if member.membership_expiry else "Lifetime"),
            ("Status", member.effective_status_label)]
    y = 26.5 * mm
    for label, val in rows:
        c.setFont("Helvetica", 5.5)
        c.setFillColor(colors.HexColor("#6B7280"))
        c.drawString(tx, y, label.upper())
        c.setFont("Helvetica-Bold", 7)
        c.setFillColor(NAVY)
        c.drawString(tx + 14 * mm, y, str(val))
        y -= 4 * mm

    # QR
    qr = ImageReader(qr_image(verify_url))
    c.drawImage(qr, CARD_W - 21 * mm, 5 * mm, 18 * mm, 18 * mm)
    c.setFont("Helvetica", 4.5)
    c.setFillColor(colors.HexColor("#6B7280"))
    c.drawCentredString(CARD_W - 12 * mm, 3.4 * mm, card.card_number)
    c.showPage()

    # ---------- Back
    c.setFillColor(NAVY)
    c.rect(0, 0, CARD_W, CARD_H, fill=1, stroke=0)
    c.setFillColor(accent)
    c.rect(0, CARD_H - 2 * mm, CARD_W, 2 * mm, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 9)
    c.drawCentredString(CARD_W / 2, CARD_H - 10 * mm, cfg.club_name.upper())
    c.setFont("Helvetica", 6)
    y = CARD_H - 16 * mm
    for line in [cfg.address, cfg.phone, cfg.email]:
        for chunk in (line or "").splitlines():
            if chunk.strip():
                c.drawCentredString(CARD_W / 2, y, chunk.strip()[:70])
                y -= 3.5 * mm
    c.setFillColor(accent)
    c.setFont("Helvetica-Oblique", 5.5)
    c.drawCentredString(CARD_W / 2, 9 * mm, (cfg.card_footer or "")[:90])
    c.setFillColor(colors.white)
    c.setFont("Helvetica", 5)
    c.drawCentredString(CARD_W / 2, 5 * mm, "Scan the QR code on the front to verify membership validity.")
    c.showPage()
    c.save()
    return buf.getvalue()
