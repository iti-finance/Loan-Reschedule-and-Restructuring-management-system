"""Repayment schedules page: the approved proposal's schedules for one loan, or for a list of loan account
numbers uploaded as a file, as one Excel workbook or a ZIP of one PDF per loan."""
import io
import re
import zipfile
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any, Optional

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import undefer, Session

from app.core.exceptions import AppError
from app.models import ApprovalWorkflow, Borrower, Branch, LoanAccount, ProposedRepaymentSchedule, Simulation
from app.services import documents
from app.services.uploads import read_table

# "Approved" = approved and every later step: communicated to the borrower, implemented in the LMS
APPROVED_STATES = ("APPROVED", "COMMUNICATED", "IMPLEMENTED")
MAX_LOANS = 2000           # loan numbers per file
MAX_SHEET_LOANS = 500      # Excel with one sheet per loan
MAX_PDF_LOANS = 500        # ZIP of PDFs
LAN_HEADERS = ("loan_account_number", "loan_account_no", "loan_account", "loan_no", "loan_number", "lan", "account_no",
               "account_number")
STATUS_TEXT = {"DRAFT": "a draft", "SUBMITTED": "submitted, awaiting checking", "UNDER_REVIEW": "under review",
               "REJECTED": "rejected"}


def read_loan_numbers(filename: str, content: bytes) -> tuple[list[str], int, int]:
    """The file's loan account numbers in order, without repeats: (numbers, rows read, repeated rows).
    The column is found by its header (Loan account number, Loan No, LAN...); a one-column file needs no header."""
    headers, rows = read_table(filename, content, MAX_LOANS * 2)
    col = next((h for h in LAN_HEADERS if h in headers), None)
    values: list[Any]
    if col:
        values = [r.get(col) for r in rows]
    elif len([h for h in headers if h]) == 1:
        only = next(h for h in headers if h)
        values = [r.get(only) for r in rows]
        if re.search(r"\d", only):       # no header row: the first number was read as the header
            values.insert(0, only.upper())
    else:
        raise AppError("Put the loan account numbers in a column headed 'Loan account number' "
                       "(or use the template)", "MISSING_COLUMNS", 422, {"missing_columns": ["Loan account number"]})
    return unique_numbers(values, "file")


def parse_pasted(text: str) -> tuple[list[str], int, int]:
    """Loan numbers pasted as text: one per line, or separated by commas, semicolons, tabs or spaces."""
    return unique_numbers(re.split(r"[\s,;]+", text or ""), "list")


def unique_numbers(values: list[Any], source: str) -> tuple[list[str], int, int]:
    """(numbers in order without repeats, values given, repeated values); blanks are skipped."""
    seen: dict[str, None] = {}
    total = 0
    for v in values:
        s = re.sub(r"^(\d+)\.0+$", r"\1", str(v).strip()) if v not in (None, "") else ""
        if not s:
            continue
        total += 1
        seen.setdefault(s.upper(), None)
    if not seen:
        raise AppError(f"The {source} has no loan account numbers", "EMPTY_FILE", 422)
    if len(seen) > MAX_LOANS:
        raise AppError(f"At most {MAX_LOANS:,} loan account numbers at a time ({len(seen):,} given); split the {source}",
                       "TOO_MANY_LOANS", 422)
    return list(seen), total, total - len(seen)


def _proposal(sim: Simulation, wf: ApprovalWorkflow, loan: LoanAccount, bor: Borrower, br: Branch) -> dict[str, Any]:
    res = {r.scenario: r for r in sim.results}
    e, p = res.get("EXISTING"), res.get("PROPOSED")
    return {"simulation_id": sim.id, "simulation_ref": sim.simulation_ref, "scheme_type": sim.scheme_type,
            "status": wf.current_status, "approved_on": wf.decided_at.date().isoformat() if wf.decided_at else None,
            "loan_account_number": loan.loan_account_number, "customer_name": bor.name, "branch": br.name,
            "existing_emi": str(e.emi) if e else None, "proposed_emi": str(p.emi) if p else None,
            "existing_tenure": e.remaining_tenure if e else None, "proposed_tenure": p.remaining_tenure if p else None,
            "instalments": p.remaining_tenure if p else None, **_relief(p)}


def _relief(p: Optional[Any]) -> dict[str, Any]:
    """A moratorium / reduced-EMI period: the proposed EMI above applies only for those months, then
    ``emi_after_period``. Empty values when the EMI is the same throughout."""
    rj = (p.result_json or {}) if p else {}
    after = rj.get("emi_after_period")
    return {"emi_after_period": str(after) if after is not None else None,
            "moratorium_months": rj.get("moratorium_months") or 0,
            "reduced_emi_months": rj.get("reduced_emi_months") or 0,
            "pre_moratorium_months": rj.get("pre_moratorium_months") or 0}


def _approved_query(scope: Optional[list[int]]):
    q = (select(Simulation, ApprovalWorkflow, LoanAccount, Borrower, Branch)
         .join(ApprovalWorkflow, ApprovalWorkflow.simulation_id == Simulation.id)
         .join(LoanAccount, LoanAccount.id == Simulation.loan_account_id)
         .join(Borrower, Borrower.id == LoanAccount.borrower_id)
         .join(Branch, Branch.id == LoanAccount.branch_id)
         .where(Simulation.is_deleted.is_(False), LoanAccount.is_deleted.is_(False),
                ApprovalWorkflow.current_status.in_(APPROVED_STATES)))
    if scope is not None:
        q = q.where(LoanAccount.branch_id.in_(scope))
    # latest approval first
    return q.order_by(ApprovalWorkflow.decided_at.desc(), Simulation.id.desc())


def approved_loans(db: Session, scope: Optional[list[int]], *, q: str = "", scheme_type: Optional[list[str]] = None,
                   status: Optional[list[str]] = None, branch_id: Optional[list[int]] = None,
                   date_from: Optional[date] = None, date_to: Optional[date] = None,
                   page: int = 1, page_size: int = 50, numbers_only: bool = False) -> dict[str, Any]:
    """Loans that have been rescheduled / restructured (an approved proposal), one row per loan with its latest
    approved proposal, for picking loans on the page. ``numbers_only``: every matching loan number (at most
    MAX_LOANS), for "select all matching"."""
    rank = func.row_number().over(partition_by=Simulation.loan_account_id,
                                  order_by=(ApprovalWorkflow.decided_at.desc(), Simulation.id.desc())).label("rk")
    inner = _approved_query(scope).order_by(None).with_only_columns(Simulation.id.label("sid"), rank)
    latest = inner.subquery()
    base = _approved_query(scope).join(latest, and_(latest.c.sid == Simulation.id, latest.c.rk == 1))
    if q.strip():
        like = f"%{q.strip()}%"
        base = base.where(or_(LoanAccount.loan_account_number.ilike(like), Borrower.name.ilike(like)))
    if scheme_type:
        base = base.where(Simulation.scheme_type.in_(scheme_type))
    if status:
        base = base.where(ApprovalWorkflow.current_status.in_([s for s in status if s in APPROVED_STATES] or ["-"]))
    if branch_id and scope is None:
        base = base.where(LoanAccount.branch_id.in_(branch_id))
    elif branch_id:
        base = base.where(LoanAccount.branch_id.in_([b for b in branch_id if b in scope] or [-1]))
    if date_from:
        base = base.where(ApprovalWorkflow.decided_at >= datetime.combine(date_from, time.min, tzinfo=timezone.utc))
    if date_to:
        base = base.where(ApprovalWorkflow.decided_at < datetime.combine(date_to + timedelta(days=1), time.min,
                                                                          tzinfo=timezone.utc))
    total = db.scalar(select(func.count()).select_from(base.order_by(None).subquery())) or 0
    if numbers_only:
        nums = db.scalars(base.with_only_columns(LoanAccount.loan_account_number).limit(MAX_LOANS)).all()
        return {"total": total, "loan_account_numbers": nums, "limit": MAX_LOANS}
    rows = db.execute(base.limit(page_size).offset((page - 1) * page_size)).all()
    return {"total": total, "page": page, "page_size": page_size,
            "items": [_proposal(sim, wf, loan, bor, br) for sim, wf, loan, bor, br in rows],
            "limits": {"loans": MAX_LOANS, "per_loan_sheets": MAX_SHEET_LOANS, "pdfs": MAX_PDF_LOANS}}


def search_loans(db: Session, q: str, scope: Optional[list[int]], limit: int = 20) -> list[dict[str, Any]]:
    """Loans with an approved proposal whose number (or borrower name) contains ``q``; each with its approved
    proposals, latest first."""
    q = q.strip()
    if len(q) < 2:
        return []
    like = f"%{q}%"
    rows = db.execute(_approved_query(scope).where(or_(LoanAccount.loan_account_number.ilike(like),
                                                       Borrower.name.ilike(like))).limit(limit * 5)).all()
    out: dict[str, dict[str, Any]] = {}
    for sim, wf, loan, bor, br in rows:
        entry = out.setdefault(loan.loan_account_number, {"loan_account_number": loan.loan_account_number,
                                                         "customer_name": bor.name, "branch": br.name, "proposals": []})
        entry["proposals"].append(_proposal(sim, wf, loan, bor, br))
    return list(out.values())[:limit]


def resolve(db: Session, numbers: list[str], scope: Optional[list[int]]) -> dict[str, Any]:
    """Each loan number -> its latest approved proposal, or why it has none. Loans outside the user's branches
    count as not found, so the answer does not reveal that they exist."""
    found: dict[str, dict[str, Any]] = {}
    loans: dict[str, LoanAccount] = {}
    for i in range(0, len(numbers), 500):
        chunk = numbers[i:i + 500]
        lq = select(LoanAccount).where(LoanAccount.loan_account_number.in_(chunk), LoanAccount.is_deleted.is_(False))
        if scope is not None:
            lq = lq.where(LoanAccount.branch_id.in_(scope))
        for loan in db.scalars(lq).all():
            loans[loan.loan_account_number.upper()] = loan
        for sim, wf, loan, bor, br in db.execute(_approved_query(scope).where(
                LoanAccount.loan_account_number.in_(chunk))).all():
            found.setdefault(loan.loan_account_number.upper(), _proposal(sim, wf, loan, bor, br))
    # why a known loan has no approved proposal: its latest proposal's status
    pending = [loans[n].id for n in numbers if n in loans and n not in found]
    latest: dict[int, str] = {}
    for i in range(0, len(pending), 500):
        for loan_id, status in db.execute(
                select(Simulation.loan_account_id, ApprovalWorkflow.current_status)
                .join(ApprovalWorkflow, ApprovalWorkflow.simulation_id == Simulation.id)
                .where(Simulation.loan_account_id.in_(pending[i:i + 500]), Simulation.is_deleted.is_(False))
                .order_by(Simulation.id.desc())).all():
            latest.setdefault(loan_id, status)
    out: dict[str, Any] = {"found": [], "not_found": [], "no_approved": []}
    for n in numbers:
        if n in found:
            out["found"].append(found[n])
        elif n not in loans:
            out["not_found"].append(n)
        else:
            status = latest.get(loans[n].id)
            reason = (f"Latest proposal is {STATUS_TEXT.get(status, status.lower())}" if status
                      else "No proposal for this loan")
            out["no_approved"].append({"loan_account_number": loans[n].loan_account_number, "reason": reason})
    return out


def _schedules(db: Session, sim_ids: list[int], include_existing: bool) -> dict[tuple[int, str], list[ProposedRepaymentSchedule]]:
    S = ProposedRepaymentSchedule
    scen = ["EXISTING", "PROPOSED"] if include_existing else ["PROPOSED"]
    out: dict[tuple[int, str], list[ProposedRepaymentSchedule]] = {}
    for i in range(0, len(sim_ids), 500):
        for r in db.scalars(select(S).options(undefer(S.report_instalment_no)).where(S.simulation_id.in_(sim_ids[i:i + 500]), S.scenario.in_(scen))
                            .order_by(S.simulation_id, S.scenario, S.instalment_no)).all():
            out.setdefault((r.simulation_id, r.scenario), []).append(r)
    return out


_HEAD_FONT, _HEAD_FILL = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="0B3D6B")
_MONEY, _DATE = "#,##,##0.00", "DD-MM-YYYY"


def _head(ws, labels: list[str]) -> list[WriteOnlyCell]:
    cells = []
    for h in labels:
        c = WriteOnlyCell(ws, value=h)
        c.font, c.fill, c.alignment = _HEAD_FONT, _HEAD_FILL, Alignment(horizontal="center", wrap_text=True)
        cells.append(c)
    return cells


def _cells(ws, values: list[Any], money: set[int], dates: set[int]) -> list[Any]:
    out: list[Any] = []
    for i, v in enumerate(values):
        if i in money or i in dates:
            c = WriteOnlyCell(ws, value=Decimal(v) if i in money and v is not None else v)
            c.number_format = _MONEY if i in money else _DATE
            out.append(c)
        else:
            out.append(v)
    return out


def _widths(ws, widths: list[int]) -> None:
    for i, w in enumerate(widths):
        ws.column_dimensions[chr(65 + i) if i < 26 else "A" + chr(65 + i - 26)].width = w


INSTALMENT_HEAD = ["Schedule", "Inst. no", "Due date", "Opening principal", "EMI", "Principal", "Interest",
                   "Closing principal"]
LOAN_HEAD = ["Loan A/c", "Borrower", "Branch", "Proposal ref", "Scheme type", "Status"]


def _instalment(r: ProposedRepaymentSchedule) -> list[Any]:
    return ["Existing" if r.scenario == "EXISTING" else "Proposed", r.report_instalment_no, r.due_date, r.opening_principal,
            r.emi, r.principal_component, r.interest_component, r.closing_principal]


def build_xlsx(db: Session, resolved: dict[str, Any], include_existing: bool, layout: str) -> bytes:
    """Summary sheet, then the instalments: all on one sheet, or one sheet per loan; a sheet lists the loans left out."""
    found = resolved["found"]
    if layout == "per_loan" and len(found) > MAX_SHEET_LOANS:
        raise AppError(f"One sheet per loan works for up to {MAX_SHEET_LOANS} loans ({len(found):,} found); "
                       "use the single-sheet layout", "TOO_MANY_LOANS", 422)
    rows = _schedules(db, [p["simulation_id"] for p in found], include_existing)
    wb = Workbook(write_only=True)

    ws = wb.create_sheet("Summary")
    _widths(ws, [16, 28, 18, 16, 14, 14, 12, 14, 14, 10, 10])
    ws.append(_head(ws, LOAN_HEAD + ["Approved on", "Existing EMI", "Proposed EMI", "Existing tenure", "Proposed tenure"]))
    for p in found:
        ws.append(_cells(ws, [p["loan_account_number"], p["customer_name"], p["branch"], p["simulation_ref"],
                              p["scheme_type"].title(), p["status"].title(),
                              date.fromisoformat(p["approved_on"]) if p["approved_on"] else None,
                              p["existing_emi"], p["proposed_emi"], p["existing_tenure"], p["proposed_tenure"]],
                         {7, 8}, {6}))

    scenarios = ("EXISTING", "PROPOSED") if include_existing else ("PROPOSED",)
    if layout == "per_loan":
        used: set[str] = set()
        for p in found:
            name = re.sub(r"[\\/?*:\[\]]", "-", p["loan_account_number"])[:31] or "Loan"
            base, k = name, 2
            while name.upper() in used or name.upper() == "SUMMARY":
                name = f"{base[:27]} ({k})"
                k += 1
            used.add(name.upper())
            s = wb.create_sheet(name)
            _widths(s, [16, 10, 8, 12, 16, 12, 12, 12, 16])
            s.append([f"{p['loan_account_number']} · {p['customer_name']} · {p['simulation_ref']} ({p['status'].title()})"])
            s.append(_head(s, ["Loan A/c"] + INSTALMENT_HEAD))
            for scen in scenarios:
                for r in rows.get((p["simulation_id"], scen), []):
                    s.append(_cells(s, [p["loan_account_number"]] + _instalment(r), {4, 5, 6, 7, 8}, {3}))
    else:
        s = wb.create_sheet("Schedules")
        _widths(s, [16, 28, 18, 16, 14, 13] + [10, 8, 12, 16, 12, 12, 12, 16])
        s.freeze_panes = "B2"
        s.append(_head(s, LOAN_HEAD + INSTALMENT_HEAD))
        for p in found:
            lead = [p["loan_account_number"], p["customer_name"], p["branch"], p["simulation_ref"],
                    p["scheme_type"].title(), p["status"].title()]
            for scen in scenarios:
                for r in rows.get((p["simulation_id"], scen), []):
                    s.append(_cells(s, lead + _instalment(r), {9, 10, 11, 12, 13}, {8}))

    left = [(n, "Not found, or not in your branches") for n in resolved["not_found"]] + \
           [(x["loan_account_number"], x["reason"]) for x in resolved["no_approved"]]
    if left:
        s = wb.create_sheet("Not included")
        _widths(s, [18, 50])
        s.append(_head(s, ["Loan A/c", "Reason"]))
        for n, why in left:
            s.append([n, why])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _rows_dicts(rs: list[ProposedRepaymentSchedule]) -> list[dict[str, Any]]:
    return [{"instalment_no": r.report_instalment_no, "due_date": r.due_date.strftime("%d-%m-%Y"),
             "opening_principal": str(r.opening_principal), "emi": str(r.emi),
             "principal_component": str(r.principal_component), "interest_component": str(r.interest_component),
             "closing_principal": str(r.closing_principal), "cumulative_interest": str(r.cumulative_interest)} for r in rs]


def build_zip(db: Session, resolved: dict[str, Any], include_existing: bool) -> bytes:
    """One PDF per loan (named by loan number), plus a list of the loans left out when there are any."""
    found = resolved["found"]
    if len(found) > MAX_PDF_LOANS:
        raise AppError(f"PDFs can be made for up to {MAX_PDF_LOANS} loans at a time ({len(found):,} found); "
                       "split the file or download Excel", "TOO_MANY_LOANS", 422)
    rows = _schedules(db, [p["simulation_id"] for p in found], include_existing)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in found:
            label = "Rescheduled" if p["scheme_type"] == "RESCHEDULING" else "Restructured"
            sections = []
            if include_existing:
                sections.append(("Existing loan", _rows_dicts(rows.get((p["simulation_id"], "EXISTING"), []))))
            sections.append((f"{label} loan", _rows_dicts(rows.get((p["simulation_id"], "PROPOSED"), []))))
            title = f"Repayment schedule - {p['loan_account_number']} - {p['customer_name']} - {p['simulation_ref']}"
            name = re.sub(r"[^A-Za-z0-9._-]+", "_", p["loan_account_number"])
            z.writestr(f"{name}_{p['simulation_ref']}.pdf", documents.schedules_pdf(title, sections))
        left = [f"{n},Not found or not in your branches" for n in resolved["not_found"]] + \
               [f"{x['loan_account_number']},{x['reason']}" for x in resolved["no_approved"]]
        if left:
            z.writestr("not_included.csv", "﻿Loan A/c,Reason\n" + "\n".join(left) + "\n")
    return buf.getvalue()


def template() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "loans"
    ws.append(["Loan account number"])
    for c in ws[1]:
        c.font, c.fill = _HEAD_FONT, _HEAD_FILL
    for n in ("VFL2500101", "VFL2500102"):
        ws.append([n])
    ws.column_dimensions["A"].width = 24
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
