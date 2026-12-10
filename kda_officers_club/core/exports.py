"""Shared CSV / Excel / PDF table exporters used by lists and reports."""
import csv
import io
from datetime import date, datetime
from decimal import Decimal

from django.http import HttpResponse
from django.utils import timezone


def _cell(v):
    if v is None:
        return ""
    if isinstance(v, datetime):
        return timezone.localtime(v).strftime("%Y-%m-%d %H:%M") if timezone.is_aware(v) else v.strftime("%Y-%m-%d %H:%M")
    if isinstance(v, date):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, bool):
        return "Yes" if v else "No"
    return v


def _safe_csv(v):
    v = _cell(v)
    # neutralise spreadsheet formula injection
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") and not v[1:2].isdigit():
        return "'" + v
    return v


def export_csv(filename, headers, rows):
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="{filename}.csv"'
    resp.write("﻿")
    w = csv.writer(resp)
    w.writerow(headers)
    for r in rows:
        w.writerow([_safe_csv(c) for c in r])
    return resp


def export_xlsx(filename, headers, rows, title="Report", subtitle=""):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    from core.models import ClubSettings

    wb = Workbook()
    ws = wb.active
    import re
    ws.title = re.sub(r"[\\/*?:\[\]]", "-", title)[:31] or "Report"
    club = ClubSettings.load().club_name
    ws.append([club.upper()])
    ws.append([title + (f" - {subtitle}" if subtitle else "")])
    ws.append([f"Generated {timezone.localtime():%d %b %Y %H:%M}"])
    ws.append([])
    ws["A1"].font = Font(bold=True, size=14, color="0B1F3A")
    ws["A2"].font = Font(bold=True, size=11)
    ws["A3"].font = Font(italic=True, size=9, color="666666")
    ws.append(list(headers))
    hdr_row = ws.max_row
    for c in ws[hdr_row]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="0B1F3A")
        c.alignment = Alignment(vertical="center")
    widths = [len(str(h)) for h in headers]
    for r in rows:
        vals = []
        for i, v in enumerate(r):
            v = _cell(v)
            if isinstance(v, Decimal):
                v = float(v)
            if isinstance(v, str) and v[:1] in ("=", "+", "@"):
                v = "'" + v
            vals.append(v)
            if i < len(widths):
                widths[i] = max(widths[i], min(len(str(v)), 50))
        ws.append(vals)
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w + 2
    ws.freeze_panes = ws.cell(row=hdr_row + 1, column=1)
    buf = io.BytesIO()
    wb.save(buf)
    resp = HttpResponse(buf.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="{filename}.xlsx"'
    return resp


def export_pdf(filename, headers, rows, title="Report", subtitle="", totals=None, landscape_mode=None):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from django.utils.html import escape as escape_html

    from core.models import ClubSettings

    if landscape_mode is None:
        landscape_mode = len(headers) > 6
    pagesize = landscape(A4) if landscape_mode else A4
    buf = io.BytesIO()
    club = ClubSettings.load()
    doc = SimpleDocTemplate(buf, pagesize=pagesize, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=14 * mm,
                            bottomMargin=14 * mm, title=title, author=club.club_name)
    ss = getSampleStyleSheet()
    cell = ParagraphStyle("cell", parent=ss["BodyText"], fontSize=7.5, leading=9)
    head = ParagraphStyle("head", parent=cell, textColor=colors.white, fontName="Helvetica-Bold")
    from core.branding import logo_path
    heading = [
        Paragraph(f"<font color='#0B1F3A' size='15'><b>{escape_html(club.club_name.upper())}</b></font>",
                  ParagraphStyle("club", parent=ss["Title"], alignment=0, spaceAfter=2)),
        Paragraph(f"<b>{escape_html(title)}</b>" + (f" &mdash; {escape_html(subtitle)}" if subtitle else ""), ss["Heading4"]),
        Paragraph(f"<font size='8' color='#666666'>Generated {timezone.localtime():%d %b %Y %H:%M}</font>", ss["Normal"]),
    ]
    lp = logo_path(club)
    if lp:
        from reportlab.platypus import Image as RLImage
        from reportlab.lib.utils import ImageReader
        iw, ih = ImageReader(lp).getSize()
        side = 18 * mm
        logo = RLImage(lp, width=side * min(1, iw / ih), height=side * min(1, ih / iw))  # proportional
        head_tbl = Table([[logo, heading]], colWidths=[side + 6 * mm, None])
        head_tbl.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                      ("LINEBELOW", (0, 0), (-1, 0), 1.5, colors.HexColor("#0B1F3A"))]))
        story = [head_tbl, Spacer(1, 1.2 * mm)]
    else:
        story = heading
    story += [Table([[""]], colWidths=[30 * mm], rowHeights=[1.2 * mm],
                    style=[("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#C9A54C"))], hAlign="LEFT"),
              Spacer(1, 4 * mm)]
    from django.utils.html import escape
    data = [[Paragraph(escape(str(h)), head) for h in headers]]
    for r in rows:
        data.append([Paragraph(escape(str(_cell(c))), cell) for c in r])
    if totals:
        data.append([Paragraph(f"<b>{escape(str(_cell(c)))}</b>", cell) for c in totals])
    avail = pagesize[0] - 24 * mm
    t = Table(data, repeatRows=1, colWidths=[avail / len(headers)] * len(headers))
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0B1F3A")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F5F9")]),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#D5DAE3")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]
    if totals:
        style.append(("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F5EBD3")))
    t.setStyle(TableStyle(style))
    story.append(t)
    if not rows:
        story.append(Paragraph("No records for the selected criteria.", ss["Normal"]))

    def footer(canvas, doc_):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.HexColor("#888888"))
        canvas.drawString(12 * mm, 8 * mm, f"{club.club_name} - Confidential")
        canvas.drawRightString(pagesize[0] - 12 * mm, 8 * mm, f"Page {doc_.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    resp = HttpResponse(buf.getvalue(), content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="{filename}.pdf"'
    return resp


def export_response(fmt, filename, headers, rows, title, subtitle="", totals=None):
    rows = list(rows)
    if fmt == "csv":
        return export_csv(filename, headers, rows + ([totals] if totals else []))
    if fmt == "xlsx":
        return export_xlsx(filename, headers, rows + ([totals] if totals else []), title=title, subtitle=subtitle)
    if fmt == "pdf":
        return export_pdf(filename, headers, rows, title=title, subtitle=subtitle, totals=totals)
    return None
