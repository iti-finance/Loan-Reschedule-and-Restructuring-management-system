"""PDF (reportlab) and Excel (openpyxl) document generation."""
import html
import io
import os
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Iterable, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.core.config import settings
from app.engine.explanation import format_inr

_FONT, _FONT_BOLD, _RUPEE_OK = "Helvetica", "Helvetica-Bold", False
for regular, bold in (("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),):
    if os.path.exists(regular) and os.path.exists(bold):
        pdfmetrics.registerFont(TTFont("DejaVu", regular))
        pdfmetrics.registerFont(TTFont("DejaVu-Bold", bold))
        # so <b> inside a Paragraph maps to the bold face
        pdfmetrics.registerFontFamily("DejaVu", normal="DejaVu", bold="DejaVu-Bold", italic="DejaVu", boldItalic="DejaVu-Bold")
        _FONT, _FONT_BOLD, _RUPEE_OK = "DejaVu", "DejaVu-Bold", True

NAVY = colors.HexColor("#EF4C38")
LIGHT = colors.white
PROPOSAL_COMPANY_NAME = "ITI Finance Limited"


def _pdf_date(value: Any) -> str:
    """Render ISO dates from loan snapshots as DD-MM-YYYY."""
    if isinstance(value, (date, datetime)):
        return value.strftime("%d-%m-%Y")
    if isinstance(value, str):
        try:
            return date.fromisoformat(value).strftime("%d-%m-%Y")
        except ValueError:
            return value
    return "-" if value is None else str(value)


_WRITTEN_DATE = re.compile(r"\b(\d{1,2}) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) (\d{4})\b")


def _pdf_text_dates(value: str) -> str:
    return _WRITTEN_DATE.sub(
        lambda m: datetime.strptime(m.group(0), "%d %b %Y").strftime("%d-%m-%Y"), value
    )


def _t(s: Any) -> str:
    s = "" if s is None else str(s)
    return s if _RUPEE_OK else s.replace("₹", "Rs. ")


_FIGURE = re.compile(r"(₹\s?[\d,]+(?:\.\d+)?|\b\d{2}-\d{2}-\d{4}\b)")


def explanation_blocks(text: str) -> list[tuple[str, str]]:
    """Borrower explanation lines as (kind, text): "# " lines are headings, "Note:" lines are footnotes."""
    out: list[tuple[str, str]] = []
    for line in text.split("\n"):
        s = line.strip()
        if not s:
            continue
        if s.startswith("# "):
            out.append(("heading", s[2:].strip()))
        elif s.lower().startswith("note:"):
            out.append(("note", s))
        else:
            out.append(("para", s))
    return out


def _emphasise(s: str) -> str:
    """Escape for ReportLab markup and bold the amounts and dates."""
    s = html.escape(_pdf_text_dates(s), quote=False)
    return _t(_FIGURE.sub(r"<b>\1</b>", s))


def inr(v: Any, decimals: bool = True) -> str:
    return _t(format_inr(Decimal(str(v)), decimals)) if v not in (None, "") else "-"


def _styles():
    ss = getSampleStyleSheet()
    base = ParagraphStyle("base", parent=ss["Normal"], fontName=_FONT, fontSize=9, leading=12)
    return {
        "base": base,
        "cell": ParagraphStyle("cell", parent=base, fontSize=8.5, leading=11, splitLongWords=1),
        "small": ParagraphStyle("small", parent=base, fontSize=7.5, leading=9.5, textColor=colors.HexColor("#444444")),
        "h1": ParagraphStyle("h1", parent=base, fontName=_FONT_BOLD, fontSize=15, leading=19, textColor=NAVY),
        "h2": ParagraphStyle("h2", parent=base, fontName=_FONT_BOLD, fontSize=11, leading=14, textColor=NAVY,
                             spaceBefore=8, spaceAfter=4),
        "center": ParagraphStyle("c", parent=base, alignment=TA_CENTER),
    }


def _table(data: list[list[Any]], widths: Optional[list[float]] = None, header: bool = True,
           font_size: float = 8.5) -> Table:
    t = Table([[c if isinstance(c, Paragraph) else _t(c) for c in r] for r in data],
              colWidths=widths, repeatRows=1 if header else 0)
    style = [
        ("FONTNAME", (0, 0), (-1, -1), _FONT),
        ("FONTSIZE", (0, 0), (-1, -1), font_size),
        ("GRID", (0, 0), (-1, -1), 0.3, NAVY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    if header:
        style += [("BACKGROUND", (0, 0), (-1, 0), NAVY), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                  ("FONTNAME", (0, 0), (-1, 0), _FONT_BOLD),
                  ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT])]
    t.setStyle(TableStyle(style))
    return t


def _header_footer(watermark: Optional[str], company_name: Optional[str] = None):
    def draw(canvas, doc):
        canvas.saveState()
        canvas.setFont(_FONT, 7)
        canvas.setFillColor(colors.grey)
        name = company_name if company_name is not None else settings.COMPANY_NAME
        canvas.drawString(15 * mm, 10 * mm, _t(f"{name} | Generated {datetime.now():%d-%m-%Y %H:%M}"))
        canvas.drawRightString(doc.pagesize[0] - 15 * mm, 10 * mm, f"Page {doc.page}")
        if watermark:
            canvas.setFont(_FONT_BOLD, 42)
            canvas.setFillColor(colors.Color(0.85, 0.1, 0.1, alpha=0.12))
            canvas.translate(doc.pagesize[0] / 2, doc.pagesize[1] / 2)
            canvas.rotate(35)
            canvas.drawCentredString(0, 0, watermark)
        canvas.restoreState()
    return draw


def _schedule_table(rows: list[dict], st, include_cumulative_interest: bool = True) -> Table:
    data = [["#", "Due date", "Opening", "EMI", "Principal", "Interest", "Closing"]]
    if include_cumulative_interest:
        data[0].append("Cum. interest")
    for r in rows:
        row = [r["instalment_no"], _pdf_date(r["due_date"]), inr(r["opening_principal"]), inr(r["emi"]),
               inr(r["principal_component"]), inr(r["interest_component"]), inr(r["closing_principal"])]
        if include_cumulative_interest:
            row.append(inr(r["cumulative_interest"]))
        data.append(row)
    tot_p = sum(Decimal(r["principal_component"]) for r in rows)
    tot_i = sum(Decimal(r["interest_component"]) for r in rows)
    tot = sum(Decimal(r["emi"]) for r in rows)
    total = ["", "Total", "", inr(tot), inr(tot_p), inr(tot_i), ""]
    if include_cumulative_interest:
        total.append("")
    data.append(total)
    widths = None if include_cumulative_interest else [10 * mm, 23 * mm, 31 * mm, 25 * mm,
                                                       30 * mm, 28 * mm, 33 * mm]
    t = _table(data, widths=widths, font_size=7.5 if include_cumulative_interest else 7)
    t.setStyle(TableStyle([("FONTNAME", (0, -1), (-1, -1), _FONT_BOLD), ("ALIGN", (2, 1), (-1, -1), "RIGHT")]))
    return t


def _continued_instalment_numbers(rows: list[dict], loan: dict[str, Any]) -> list[dict]:
    """Use the uploaded continuation, or infer it when future rows are numbered from 1."""
    if not rows:
        return rows
    next_no = max(1, int(loan["original_tenure"]) - int(loan["remaining_instalments"]) + 1)
    actual = loan.get("actual_schedule") or []
    first_actual = min(int(row["instalment_no"]) for row in actual) if actual else 1
    first_no = first_actual if first_actual > 1 else next_no
    offset = max(0, first_no - int(rows[0]["instalment_no"]))
    return [{**row, "instalment_no": int(row["instalment_no"]) + offset} for row in rows] if offset else rows


def proposal_pdf(detail: dict[str, Any], prepared_by: dict[str, str], approved_by: Optional[dict[str, str]]) -> bytes:
    st = _styles()
    buf = io.BytesIO()
    status = detail["status"]
    final = status in ("APPROVED", "COMMUNICATED", "IMPLEMENTED")
    watermark = None if final else "DRAFT - SUBJECT TO APPROVAL"
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                            topMargin=15 * mm, bottomMargin=18 * mm,
                            title=f"Proposal {detail['simulation_ref']}")
    loan = detail["loan_snapshot"]
    e, p, comp = detail["existing"], detail["proposed"], detail["comparison"]
    scheme_label = "Rescheduling" if detail["scheme_type"] == "RESCHEDULING" else "Restructuring"
    story: list[Any] = []

    head: list[Any] = []
    if settings.COMPANY_LOGO_PATH and os.path.exists(settings.COMPANY_LOGO_PATH):
        head.append(Image(settings.COMPANY_LOGO_PATH, width=28 * mm, height=14 * mm, kind="proportional"))
    head.append(Paragraph("<b>Annex D</b>", st["h1"]))
    story.append(Table([head], colWidths=[32 * mm, None] if len(head) == 2 else None,
                       style=[("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(f"Loan Repayment Proposal - {scheme_label}", st["h1"]))
    story.append(Paragraph(f"Reference: {detail['simulation_ref']} (Revision {detail['revision_no']}) &nbsp;&nbsp; "
                           f"Date: {datetime.now():%d-%m-%Y} &nbsp;&nbsp; Status: {status.replace('_', ' ').title()}",
                           st["small"]))

    story.append(Paragraph("Borrower and loan details", st["h2"]))
    loan_details = [
        ["Borrower name", loan["customer_name"], "Loan account no.", loan["loan_account_number"]],
        ["Original tenure (months)", loan["original_tenure"],
         "Vehicle reg. no.", loan.get("vehicle_registration_number") or "-"],
        ["Branch", loan["branch_name"], "Product", loan["product_name"]],
        ["Principal outstanding", inr(loan["principal_outstanding"]), "Current EMI", inr(loan["emi"])],
        ["Interest rate", f"{Decimal(loan['interest_rate']):.2f}% p.a.", "Pending EMIs", loan["remaining_instalments"]],
        ["Total overdue", inr(e["overdue_total"]), "Data as of", _pdf_date(loan.get("as_of_date"))],
    ]
    story.append(_table([[Paragraph(html.escape(_t(value)), st["cell"]) for value in row]
                         for row in loan_details], header=False,
                        widths=[38 * mm, 52 * mm, 38 * mm, 52 * mm]))

    story.append(Paragraph(f"Selected scheme: {_t(detail['scheme_name'])} (version {detail['scheme_version_no']})", st["h2"]))
    stepped = p.get("emi_after_period") is not None
    if p.get("moratorium_months"):
        emi_terms = [[f"Moratorium (no EMI, first {p['moratorium_months']} instalments)", inr(p["emi"])],
                     ["Interest during moratorium (added to loan)", inr(p["moratorium_interest_amount"])],
                     ["EMI after the moratorium", inr(p["emi_after_period"])]]
    elif stepped and p.get("pre_moratorium_months"):
        pre, k = p["pre_moratorium_months"], p["reduced_emi_months"]
        emi_terms = [[f"Moratorium (no EMI, first {pre} instalments)", inr(0)],
                     ["Interest during moratorium (added to loan)", inr(p["moratorium_interest_amount"])],
                     [f"Reduced EMI (instalments {pre + 1}–{pre + k})", inr(p["emi"])],
                     ["EMI after the reduced period", inr(p["emi_after_period"])]]
    elif stepped:
        emi_terms = [[f"Reduced EMI (first {p['reduced_emi_months']} instalments)", inr(p["emi"])],
                     ["EMI after the reduced period", inr(p["emi_after_period"])]]
    else:
        emi_terms = [["Proposed EMI", inr(p["emi"])]]
    terms = [["Proposed principal", inr(p["principal_outstanding"])],
             *emi_terms,
             ["Number of remaining instalments", p["remaining_tenure"]],
             ["Interest rate", f"{Decimal(p['interest_rate']):.2f}% p.a."],
             ["Last EMI date", _pdf_date(p["maturity_date"])]]
    if detail["scheme_type"] == "RESTRUCTURING":
        terms.insert(0, ["Overdue added to loan", inr(p["overdue_capitalised"])])
        terms.append(["Dues payable separately", inr(p["overdue_payable_separately"])])
    if Decimal(p.get("processing_fee") or 0) > 0:
        terms.append(["Processing fee", inr(p["processing_fee"])])
    story.append(_table([[Paragraph(html.escape(_t(value)), st["cell"]) for value in row]
                         for row in terms], header=False, widths=[60 * mm, 60 * mm]))

    story.append(Paragraph("Existing vs proposed", st["h2"]))
    rows = [["Particulars", "Existing", "Proposed", "Change", "Impact"]]
    for m in comp["metrics"]:
        is_money = m["metric"] not in ("remaining_tenure", "maturity_date", "interest_rate")
        fmt = (lambda x: inr(x)) if is_money else (lambda x: _pdf_date(x) if m["metric"] == "maturity_date" else x)
        impact = {"BENEFIT": "Favourable", "COST": "Additional cost", "NEUTRAL": "-"}[m["direction"]]
        rows.append([Paragraph(html.escape(m["label"]), st["small"]), fmt(m["existing"]),
                     fmt(m["proposed"]), fmt(m["change"]) if is_money else m["change"], impact])
    t = _table(rows, widths=[55 * mm, 33 * mm, 33 * mm, 30 * mm, 29 * mm])
    for i, m in enumerate(comp["metrics"], start=1):
        color = {"COST": NAVY}.get(m["direction"])
        if color:
            t.setStyle(TableStyle([("TEXTCOLOR", (4, i), (4, i), color)]))
    story.append(t)
    story.append(Spacer(1, 2 * mm))
    story.append(Paragraph(f"<b>Overall:</b> {_t(comp['verdict'])}", st["base"]))

    story.append(Paragraph("What this means for you", st["h2"]))
    for kind, text in explanation_blocks(detail["explanation_text"] or ""):
        markup = _emphasise(text)
        if kind == "heading":
            story.append(Paragraph(f"<b>{markup}</b>", st["base"]))
        elif kind == "note":
            story.append(Paragraph(markup, st["small"]))
        else:
            story.append(Paragraph(markup, st["base"]))
        story.append(Spacer(1, 1.5 * mm))

    story.append(Paragraph("Important terms and conditions", st["h2"]))
    tnc = [
        "This proposal is based on loan data as of the date shown and is subject to our company's internal approval.",
        "Figures are computed by the lender's system on a reducing balance basis; the final schedule issued by the "
        "lender on implementation will prevail.",
        "Amounts shown as payable separately must be paid as advised by the branch.",
        "Any change in payments or dues after the data date may change the figures in this proposal.",
    ]
    for i, line in enumerate(tnc, 1):
        story.append(Paragraph(f"{i}. {_t(line)}", st["small"]))

    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(
        "<b>Disclaimer:</b> " + ("This proposal has been approved internally." if final else
                                 "This is a draft proposal and is NOT an offer. It is subject to internal approval."),
        st["small"]))
    story.append(Spacer(1, 6 * mm))
    sign = [["Prepared by", "Authorised by"],
            [f"{prepared_by['name']}\n{prepared_by.get('designation') or ''}\nEmp. code: {prepared_by.get('code') or '-'}",
             (f"{approved_by['name']}\n{approved_by.get('designation') or ''}\nEmp. code: {approved_by.get('code') or '-'}"
              if approved_by else "Pending approval")]]
    story.append(_table(sign, widths=[90 * mm, 90 * mm]))

    story.append(PageBreak())
    story.append(Paragraph("Proposed month-wise repayment schedule", st["h2"]))
    story.append(_schedule_table(_continued_instalment_numbers(detail["proposed_schedule"], loan), st,
                                 include_cumulative_interest=False))
    doc.build(story, onFirstPage=_header_footer(watermark, PROPOSAL_COMPANY_NAME),
              onLaterPages=_header_footer(watermark, PROPOSAL_COMPANY_NAME))
    return buf.getvalue()


def schedules_pdf(title: str, sections: list[tuple[str, list[dict]]]) -> bytes:
    st = _styles()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm,
                            topMargin=12 * mm, bottomMargin=15 * mm, title=title)
    story: list[Any] = [Paragraph(_t(title), st["h1"])]
    for i, (name, rows) in enumerate(sections):
        if i:
            story.append(PageBreak())
        story.append(Paragraph(_t(name), st["h2"]))
        story.append(_schedule_table(rows, st))
    doc.build(story, onFirstPage=_header_footer(None), onLaterPages=_header_footer(None))
    return buf.getvalue()


def _xl_sheet(ws, headers: list[str], rows: Iterable[Iterable[Any]], money_cols: Iterable[int] = ()) -> None:
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="0B3D6B")
        c.alignment = Alignment(horizontal="center", wrap_text=True)
    mc = set(money_cols)
    for r in rows:
        out = []
        for i, v in enumerate(r):
            if i in mc and v not in (None, ""):
                v = Decimal(str(v))
            out.append(v)
        ws.append(out)
    for i in mc:
        for cell in list(ws.iter_cols(min_col=i + 1, max_col=i + 1, min_row=2))[0] if ws.max_row > 1 else []:
            cell.number_format = "#,##,##0.00"
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = max(12, min(40, max(len(str(c.value or "")) for c in col) + 2))
    ws.freeze_panes = "A2"


SCHEDULE_HEADERS = ["Instalment", "Due date", "Opening principal", "EMI", "Principal", "Interest",
                    "Closing principal", "Cumulative interest"]


def schedules_xlsx(sections: list[tuple[str, list[dict]]], summary: Optional[list[list[Any]]] = None,
                   loan_number: str = "") -> bytes:
    """One sheet per schedule; every instalment row starts with the loan number, so rows stay traceable when
    copied or combined with other loans' schedules."""
    wb = Workbook()
    wb.remove(wb.active)
    if summary:
        ws = wb.create_sheet("Summary")
        _xl_sheet(ws, summary[0], summary[1:])
    for name, rows in sections:
        ws = wb.create_sheet(name[:31])
        _xl_sheet(ws, ["Loan No"] + SCHEDULE_HEADERS,
                  ([loan_number, r["instalment_no"], r["due_date"], r["opening_principal"], r["emi"],
                    r["principal_component"], r["interest_component"], r["closing_principal"],
                    r["cumulative_interest"]] for r in rows), money_cols=range(3, 9))
        n = len(rows) + 1
        ws.append(["Total", "", "", "", f"=SUM(E2:E{n})", f"=SUM(F2:F{n})", f"=SUM(G2:G{n})", "", ""])
        for c in ws[ws.max_row]:
            c.font = Font(bold=True)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


xl_sheet = _xl_sheet   # styled header row + data rows, for callers building their own workbook


def table_xlsx(sheet: str, headers: list[str], rows: list[list[Any]], money_cols: Iterable[int] = (),
               date_cols: Iterable[int] = ()) -> bytes:
    wb = Workbook()
    ws = wb.active
    # Excel forbids \ / ? * : [ ] in sheet names and caps them at 31 characters
    ws.title = "".join("-" if c in '\\/?*:[]' else c for c in sheet)[:31].strip() or "Sheet1"
    _xl_sheet(ws, headers, rows, money_cols)
    for i in date_cols:  # real Excel dates, shown DD-MM-YYYY like the upload template
        for cell in (list(ws.iter_cols(min_col=i + 1, max_col=i + 1, min_row=2))[0] if ws.max_row > 1 else []):
            cell.number_format = "DD-MM-YYYY"
    ws.freeze_panes = "B2"   # keep the header row and the first column visible
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def table_pdf(title: str, headers: list[str], rows: list[list[Any]], filters: str = "") -> bytes:
    st = _styles()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=10 * mm, rightMargin=10 * mm,
                            topMargin=12 * mm, bottomMargin=15 * mm, title=title)
    story: list[Any] = [Paragraph(_t(title), st["h1"])]
    if filters:
        story.append(Paragraph(_t(filters), st["small"]))
    story.append(Spacer(1, 3 * mm))
    story.append(_table([headers] + [[("" if c is None else c) for c in r] for r in rows], font_size=7))
    doc.build(story, onFirstPage=_header_footer(None), onLaterPages=_header_footer(None))
    return buf.getvalue()
