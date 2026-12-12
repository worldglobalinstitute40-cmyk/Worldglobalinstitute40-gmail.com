"""PDF generation: certificates, student ID cards, tabular exports (ReportLab)."""
from __future__ import annotations

import io
from pathlib import Path

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode import qr
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

EMERALD = colors.HexColor("#064e3b")
EMERALD_2 = colors.HexColor("#047857")
GOLD = colors.HexColor("#c9a227")
GOLD_LIGHT = colors.HexColor("#f3e5ab")
INK = colors.HexColor("#1f2937")
ACADEMY = "WORLD GLOBAL INSTITUTE & QURAN ACADEMY"
TAGLINE = "Knowledge for Every Home, Education for Everyone."


def _qr(c, data: str, x, y, size):
    w = qr.QrCodeWidget(data)
    b = w.getBounds()
    d = Drawing(size, size, transform=[size / (b[2] - b[0]), 0, 0, size / (b[3] - b[1]), 0, 0])
    d.add(w)
    renderPDF.draw(d, c, x, y)


def _logo(c, logo_path: Path | None, cx, cy, r):
    if logo_path and logo_path.exists():
        c.drawImage(ImageReader(str(logo_path)), cx - r, cy - r, 2 * r, 2 * r, mask="auto", preserveAspectRatio=True)
        return
    # emblem: gold ring, 8-point star, monogram
    c.setFillColor(EMERALD)
    c.setStrokeColor(GOLD)
    c.setLineWidth(r * 0.08)
    c.circle(cx, cy, r, fill=1, stroke=1)
    c.saveState()
    c.translate(cx, cy)
    c.setStrokeColor(GOLD)
    c.setLineWidth(r * 0.04)
    for rot in (0, 45):
        c.saveState()
        c.rotate(rot)
        s = r * 0.62
        c.rect(-s / 2, -s / 2, s, s, fill=0, stroke=1)
        c.restoreState()
    c.restoreState()
    c.setFillColor(GOLD)
    c.setFont("Helvetica-Bold", r * 0.42)
    c.drawCentredString(cx, cy - r * 0.15, "WGI")


def _pattern_border(c, w, h, m):
    c.setStrokeColor(EMERALD)
    c.setLineWidth(10)
    c.rect(m, m, w - 2 * m, h - 2 * m)
    c.setStrokeColor(GOLD)
    c.setLineWidth(2.5)
    c.rect(m + 10, m + 10, w - 2 * m - 20, h - 2 * m - 20)
    c.setLineWidth(0.8)
    c.rect(m + 15, m + 15, w - 2 * m - 30, h - 2 * m - 30)
    # corner stars
    for x, y in ((m + 30, m + 30), (w - m - 30, m + 30), (m + 30, h - m - 30), (w - m - 30, h - m - 30)):
        c.saveState()
        c.translate(x, y)
        c.setStrokeColor(GOLD)
        c.setLineWidth(1.4)
        for rot in (0, 45):
            c.saveState()
            c.rotate(rot)
            c.rect(-9, -9, 18, 18)
            c.restoreState()
        c.restoreState()


def certificate_pdf(*, student_name: str, course_name: str, cert_code: str, issue_date: str,
                    verify_url: str, signatory: str, logo_path: Path | None = None,
                    signature_path: Path | None = None) -> bytes:
    buf = io.BytesIO()
    w, h = landscape(A4)
    c = canvas.Canvas(buf, pagesize=(w, h))
    c.setTitle(f"Certificate {cert_code}")
    c.setFillColor(colors.HexColor("#fffdf6"))
    c.rect(0, 0, w, h, fill=1, stroke=0)
    _pattern_border(c, w, h, 18)

    _logo(c, logo_path, w / 2, h - 95, 34)
    c.setFillColor(EMERALD)
    c.setFont("Helvetica-Bold", 17)
    c.drawCentredString(w / 2, h - 150, ACADEMY)
    c.setFillColor(GOLD)
    c.setFont("Times-Italic", 11)
    c.drawCentredString(w / 2, h - 166, TAGLINE)

    c.setFillColor(EMERALD)
    c.setFont("Times-Bold", 38)
    c.drawCentredString(w / 2, h - 222, "Certificate of Completion")
    c.setFillColor(INK)
    c.setFont("Times-Roman", 14)
    c.drawCentredString(w / 2, h - 256, "This is to certify that")
    c.setFillColor(EMERALD_2)
    size = 32 if len(student_name) < 30 else 24
    c.setFont("Times-BoldItalic", size)
    c.drawCentredString(w / 2, h - 298, student_name)
    c.setStrokeColor(GOLD)
    c.setLineWidth(1)
    c.line(w / 2 - 190, h - 308, w / 2 + 190, h - 308)
    c.setFillColor(INK)
    c.setFont("Times-Roman", 14)
    c.drawCentredString(w / 2, h - 336, "has successfully completed the course")
    c.setFillColor(EMERALD)
    c.setFont("Helvetica-Bold", 20)
    c.drawCentredString(w / 2, h - 366, course_name)
    c.setFillColor(INK)
    c.setFont("Times-Roman", 12)
    c.drawCentredString(w / 2, h - 390, "having met all academic requirements, including the final examination.")

    # footer: date | signature | QR
    y = 92
    c.setFont("Helvetica", 10)
    c.setFillColor(INK)
    c.drawCentredString(170, y + 22, issue_date)
    c.line(95, y + 16, 245, y + 16)
    c.setFont("Helvetica-Bold", 10)
    c.drawCentredString(170, y + 2, "Date of Issue")

    if signature_path and signature_path.exists():
        c.drawImage(ImageReader(str(signature_path)), w / 2 - 60, y + 18, 120, 40, mask="auto", preserveAspectRatio=True)
    c.line(w / 2 - 90, y + 16, w / 2 + 90, y + 16)
    c.setFont("Helvetica-Bold", 10)
    c.drawCentredString(w / 2, y + 2, signatory)
    c.setFont("Helvetica", 9)
    c.drawCentredString(w / 2, y - 11, "Authorized Signature")

    _qr(c, verify_url, w - 230, y - 18, 78)
    c.setFont("Helvetica-Bold", 9)
    c.setFillColor(EMERALD)
    c.drawString(w - 148, y + 40, "Certificate ID")
    c.setFont("Courier-Bold", 10)
    c.setFillColor(INK)
    c.drawString(w - 148, y + 27, cert_code)
    c.setFont("Helvetica", 7.5)
    c.drawString(w - 148, y + 14, "Scan the QR code or verify at")
    c.drawString(w - 148, y + 4, verify_url.split("/verify")[0] + "/verify")
    c.showPage()
    c.save()
    return buf.getvalue()


def id_card_pdf(*, full_name: str, student_code: str, course: str, photo_path: Path | None,
                verify_url: str, valid_text: str, logo_path: Path | None = None) -> bytes:
    """CR80 card (85.6 x 54 mm), front and back on two pages."""
    buf = io.BytesIO()
    w, h = 85.6 * mm, 54 * mm
    c = canvas.Canvas(buf, pagesize=(w, h))
    c.setTitle(f"Student ID {student_code}")
    # front
    c.setFillColor(colors.white)
    c.rect(0, 0, w, h, fill=1, stroke=0)
    c.setFillColor(EMERALD)
    c.rect(0, h - 14 * mm, w, 14 * mm, fill=1, stroke=0)
    c.setFillColor(GOLD)
    c.rect(0, h - 15 * mm, w, 1 * mm, fill=1, stroke=0)
    _logo(c, logo_path, 7.5 * mm, h - 7 * mm, 5 * mm)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 6.4)
    c.drawString(14 * mm, h - 6 * mm, "WORLD GLOBAL INSTITUTE")
    c.drawString(14 * mm, h - 9 * mm, "& QURAN ACADEMY")
    c.setFillColor(GOLD_LIGHT)
    c.setFont("Helvetica", 4.6)
    c.drawString(14 * mm, h - 12 * mm, "STUDENT IDENTITY CARD")
    # photo
    px, py, pw, ph = 4 * mm, 6 * mm, 20 * mm, 25 * mm
    c.setStrokeColor(GOLD)
    c.setLineWidth(1)
    if photo_path and photo_path.exists():
        c.drawImage(ImageReader(str(photo_path)), px, py, pw, ph, preserveAspectRatio=True, anchor="c")
    else:
        c.setFillColor(colors.HexColor("#e5e7eb"))
        c.rect(px, py, pw, ph, fill=1, stroke=0)
        c.setFillColor(colors.HexColor("#6b7280"))
        c.setFont("Helvetica", 5)
        c.drawCentredString(px + pw / 2, py + ph / 2, "PHOTO")
    c.rect(px, py, pw, ph, fill=0, stroke=1)
    # details
    x = 27 * mm
    c.setFillColor(INK)
    c.setFont("Helvetica-Bold", 8 if len(full_name) < 24 else 6.5)
    c.drawString(x, 30 * mm, full_name[:34])
    rows = [("Student ID", student_code), ("Course", course[:30]), ("Valid", valid_text)]
    yy = 25 * mm
    for k, v in rows:
        c.setFont("Helvetica", 4.8)
        c.setFillColor(colors.HexColor("#6b7280"))
        c.drawString(x, yy, k.upper())
        c.setFont("Helvetica-Bold", 6.2)
        c.setFillColor(EMERALD)
        c.drawString(x, yy - 2.6 * mm, v)
        yy -= 6.4 * mm
    _qr(c, verify_url, w - 17 * mm, 3 * mm, 15 * mm)
    c.setFillColor(EMERALD)
    c.rect(0, 0, w, 1.6 * mm, fill=1, stroke=0)
    c.showPage()
    # back
    c.setFillColor(EMERALD)
    c.rect(0, 0, w, h, fill=1, stroke=0)
    c.setStrokeColor(GOLD)
    c.rect(2 * mm, 2 * mm, w - 4 * mm, h - 4 * mm, fill=0, stroke=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 7)
    c.drawCentredString(w / 2, h - 10 * mm, ACADEMY)
    c.setFont("Helvetica", 5.5)
    lines = [
        "This card is the property of the academy and is non-transferable.",
        "Scan the QR code on the front to verify this student.",
        "If found, please contact:",
        "WhatsApp: 0334-0600315",
        "Email: Worldglobalinstitute40@gmail.com",
    ]
    y = h - 17 * mm
    for ln in lines:
        c.drawCentredString(w / 2, y, ln)
        y -= 4.2 * mm
    c.setFillColor(GOLD)
    c.setFont("Times-Italic", 6)
    c.drawCentredString(w / 2, 6 * mm, TAGLINE)
    c.showPage()
    c.save()
    return buf.getvalue()


def table_pdf(title: str, headers: list[str], rows: list[list]) -> bytes:
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=24, rightMargin=24, topMargin=28, bottomMargin=24,
                            title=title)
    ss = getSampleStyleSheet()
    cell = ss["BodyText"].clone("cell", fontSize=7.5, leading=9)
    data = [[Paragraph(f"<b>{h}</b>", cell) for h in headers]]
    for r in rows:
        data.append([Paragraph(str("" if v is None else v).replace("&", "&amp;").replace("<", "&lt;"), cell) for v in r])
    t = Table(data, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), GOLD_LIGHT),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#d1d5db")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f0fdf4")]),
    ]))
    story = [Paragraph(f"<font color='#064e3b'><b>{ACADEMY}</b></font>", ss["Title"]),
             Paragraph(title, ss["Heading2"]), Spacer(1, 6), t]
    doc.build(story)
    return buf.getvalue()


def table_xlsx(title: str, headers: list[str], rows: list[list]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = title[:30]
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="064E3B")
    for r in rows:
        ws.append(["" if v is None else v for v in r])
    for col in ws.columns:
        width = max(len(str(c.value or "")) for c in col)
        ws.column_dimensions[col[0].column_letter].width = min(48, max(10, width + 2))
    ws.freeze_panes = "A2"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
