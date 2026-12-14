"""MIS reports and dashboard aggregates."""
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, Optional

from sqlalchemy import Float, and_, case, exists, extract, func, or_, select
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import undefer, Session, aliased
from sqlalchemy.sql.functions import FunctionElement

from app.core.exceptions import AppError
from app.models import (ApprovalHistory, ApprovalWorkflow, Branch, Borrower, LoanAccount, Product,
                        ProposedRepaymentSchedule, SchemeMaster, SchemeVersion, SignedAcceptance, Simulation,
                        SimulationBatch, SimulationResult, User)

E = aliased(SimulationResult)
P = aliased(SimulationResult)
Maker = aliased(User)
Approver = aliased(User)

DPD_BUCKETS = {"0": (0, 0), "1-30": (1, 30), "31-60": (31, 60), "61-90": (61, 90), "90+": (91, 100000)}
PENDING = ("SUBMITTED", "UNDER_REVIEW")
APPROVED = ("APPROVED", "COMMUNICATED", "IMPLEMENTED")


@dataclass
class ReportFilters:
    """Every list filter takes several values (any of them matches); empty or None = no filter."""
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    branch_id: Optional[list[int]] = None
    state: Optional[list[str]] = None
    product_id: Optional[list[int]] = None
    scheme_type: Optional[list[str]] = None
    dpd_bucket: Optional[list[str]] = None
    loan_account_number: Optional[str] = None
    status: Optional[list[str]] = None
    maker_id: Optional[list[int]] = None
    approver_id: Optional[list[int]] = None
    batch_id: Optional[list[int]] = None          # proposals saved from these bulk simulation runs
    include_existing: Optional[bool] = None       # schedule report: the current-loan schedule as well

    def describe(self) -> str:
        parts = [f"{k}={'|'.join(map(str, v)) if isinstance(v, list) else v}"
                 for k, v in self.__dict__.items() if v not in (None, "", [])]
        return "Filters: " + (", ".join(parts) if parts else "none")


def _base(f: ReportFilters, scope_branch: Optional[list[int]]):
    q = (select(Simulation, E, P, LoanAccount, Borrower, Branch, Product, ApprovalWorkflow, SchemeMaster,
                SchemeVersion, Maker, Approver)
         .join(E, and_(E.simulation_id == Simulation.id, E.scenario == "EXISTING"))
         .join(P, and_(P.simulation_id == Simulation.id, P.scenario == "PROPOSED"))
         .join(LoanAccount, LoanAccount.id == Simulation.loan_account_id)
         .join(Borrower, Borrower.id == LoanAccount.borrower_id)
         .join(Branch, Branch.id == LoanAccount.branch_id)
         .join(Product, Product.id == LoanAccount.product_id)
         .join(ApprovalWorkflow, ApprovalWorkflow.simulation_id == Simulation.id)
         .join(SchemeVersion, SchemeVersion.id == Simulation.scheme_version_id)
         .join(SchemeMaster, SchemeMaster.id == SchemeVersion.scheme_id)
         .join(Maker, Maker.id == ApprovalWorkflow.maker_id)
         .outerjoin(Approver, Approver.id == ApprovalWorkflow.approver_id)
         .where(Simulation.is_deleted.is_(False)))
    return _apply_filters(q, f, scope_branch).order_by(Simulation.created_at.desc())


def _apply_filters(q, f: ReportFilters, scope_branch: Optional[list[int]]):
    """Filters shared by the reports and the dashboard. ``q`` must already join E, P, LoanAccount, Branch and
    ApprovalWorkflow."""
    if f.date_from:
        q = q.where(Simulation.created_at >= datetime.combine(f.date_from, time.min, tzinfo=timezone.utc))
    if f.date_to:
        q = q.where(Simulation.created_at < datetime.combine(f.date_to + timedelta(days=1), time.min, tzinfo=timezone.utc))
    if scope_branch is not None:
        q = q.where(LoanAccount.branch_id.in_(scope_branch))
    elif f.branch_id:
        q = q.where(LoanAccount.branch_id.in_(f.branch_id))
    if f.state:
        q = q.where(Branch.state.in_(f.state))
    if f.product_id:
        q = q.where(LoanAccount.product_id.in_(f.product_id))
    if f.scheme_type:
        q = q.where(Simulation.scheme_type.in_(f.scheme_type))
    if f.dpd_bucket:
        if any(b not in DPD_BUCKETS for b in f.dpd_bucket):
            raise AppError("Invalid DPD bucket", "INVALID_FILTER", 422)
        q = q.where(or_(*(LoanAccount.current_dpd.between(*DPD_BUCKETS[b]) for b in f.dpd_bucket)))
    if f.loan_account_number:
        q = q.where(LoanAccount.loan_account_number == f.loan_account_number)
    if f.status:
        q = q.where(ApprovalWorkflow.current_status.in_(f.status))
    if f.maker_id:
        q = q.where(ApprovalWorkflow.maker_id.in_(f.maker_id))
    if f.approver_id:
        q = q.where(ApprovalWorkflow.approver_id.in_(f.approver_id))
    if f.batch_id:
        q = q.where(Simulation.batch_id.in_(f.batch_id))
    return q


def _row(t) -> dict[str, Any]:
    sim, e, p, loan, bor, br, prod, wf, sm, sv, mk, ap = t
    emi_red = e.emi - p.emi
    return {
        "simulation_ref": sim.simulation_ref, "created_at": sim.created_at.date().isoformat() if sim.created_at else None,
        "loan_account_number": loan.loan_account_number, "customer_name": bor.name, "branch": br.name,
        "state": br.state, "product": prod.name, "dpd": loan.current_dpd, "scheme_type": sim.scheme_type,
        "scheme": f"{sm.name} v{sv.version_no}", "status": wf.current_status,
        "existing_pos": e.principal_outstanding, "revised_pos": p.principal_outstanding,
        "overdue_total": e.overdue_total, "overdue_capitalised": p.overdue_capitalised,
        "existing_emi": e.emi, "proposed_emi": p.emi, "emi_reduction": emi_red,
        "emi_reduction_pct": (emi_red / e.emi * 100).quantize(Decimal("0.01")) if e.emi else Decimal("0"),
        "existing_tenure": e.remaining_tenure, "proposed_tenure": p.remaining_tenure,
        "additional_tenure": p.remaining_tenure - e.remaining_tenure,
        "existing_interest": e.total_future_interest, "proposed_interest": p.total_future_interest,
        "additional_interest": p.total_future_interest - e.total_future_interest,
        "existing_repayment": e.total_future_repayment, "proposed_repayment": p.total_future_repayment,
        "repayment_difference": p.total_future_repayment - e.total_future_repayment,
        "verdict": (sim.input_snapshot.get("comparison") or {}).get("verdict_code"),
        "maker": mk.full_name, "approver": ap.full_name if ap else None,
    }


Column = tuple[str, str, bool]  # key, label, is_money

DETAIL_COLS: dict[str, list[Column]] = {
    "RESCHEDULING_REGISTER": [("simulation_ref", "Ref", False), ("created_at", "Date", False),
        ("loan_account_number", "Loan A/c", False), ("customer_name", "Borrower", False), ("branch", "Branch", False),
        ("product", "Product", False), ("dpd", "DPD", False), ("existing_emi", "Existing EMI", True),
        ("proposed_emi", "Proposed EMI", True), ("additional_tenure", "Addl. tenure", False),
        ("additional_interest", "Addl. interest", True), ("status", "Status", False), ("maker", "Maker", False)],
    "RESTRUCTURING_REGISTER": [("simulation_ref", "Ref", False), ("created_at", "Date", False),
        ("loan_account_number", "Loan A/c", False), ("customer_name", "Borrower", False), ("branch", "Branch", False),
        ("existing_pos", "Existing POS", True), ("overdue_total", "Total overdue", True),
        ("overdue_capitalised", "Capitalised", True), ("revised_pos", "Revised POS", True),
        ("existing_emi", "Existing EMI", True), ("proposed_emi", "Revised EMI", True),
        ("proposed_tenure", "Revised tenure", False), ("status", "Status", False)],
    "PENDING_APPROVAL": [("simulation_ref", "Ref", False), ("created_at", "Date", False),
        ("loan_account_number", "Loan A/c", False), ("customer_name", "Borrower", False), ("branch", "Branch", False),
        ("scheme_type", "Scheme type", False), ("scheme", "Scheme", False), ("proposed_emi", "Proposed EMI", True),
        ("status", "Status", False), ("maker", "Maker", False)],
    "APPROVED_CASES": [("simulation_ref", "Ref", False), ("created_at", "Date", False),
        ("loan_account_number", "Loan A/c", False), ("customer_name", "Borrower", False), ("branch", "Branch", False),
        ("scheme_type", "Scheme type", False), ("revised_pos", "Revised POS", True),
        ("proposed_emi", "Approved EMI", True), ("proposed_tenure", "Tenure", False), ("status", "Status", False),
        ("maker", "Maker", False), ("approver", "Approver", False)],
    "EMI_REDUCTION": [("simulation_ref", "Ref", False), ("loan_account_number", "Loan A/c", False),
        ("customer_name", "Borrower", False), ("scheme_type", "Scheme type", False),
        ("existing_emi", "Existing EMI", True), ("proposed_emi", "Proposed EMI", True),
        ("emi_reduction", "Reduction", True), ("emi_reduction_pct", "Reduction %", False), ("status", "Status", False)],
    "ADDITIONAL_INTEREST": [("simulation_ref", "Ref", False), ("loan_account_number", "Loan A/c", False),
        ("customer_name", "Borrower", False), ("scheme_type", "Scheme type", False),
        ("existing_interest", "Existing interest", True), ("proposed_interest", "Proposed interest", True),
        ("additional_interest", "Additional interest", True), ("additional_tenure", "Addl. tenure", False)],
    "BORROWER_BENEFIT": [("simulation_ref", "Ref", False), ("loan_account_number", "Loan A/c", False),
        ("customer_name", "Borrower", False), ("scheme_type", "Scheme type", False),
        ("emi_reduction", "Monthly relief", True), ("additional_tenure", "Addl. months", False),
        ("additional_interest", "Addl. interest", True), ("repayment_difference", "Total repayment change", True),
        ("verdict", "Assessment", False)],
}

# Accounts actually rescheduled / restructured (proposal implemented in the LMS), dated by implementation.
IMPLEMENTED_COLS: list[Column] = [
    ("implemented_on", "Implemented on", False), ("implementation_reference", "LMS ref", False),
    ("simulation_ref", "Proposal ref", False), ("loan_account_number", "Loan A/c", False),
    ("customer_name", "Borrower", False), ("branch", "Branch", False), ("product", "Product", False),
    ("scheme_type", "Scheme type", False), ("scheme", "Scheme", False),
    ("existing_pos", "Existing POS", True), ("overdue_capitalised", "Capitalised", True),
    ("revised_pos", "Revised POS", True), ("existing_emi", "Existing EMI", True), ("proposed_emi", "Revised EMI", True),
    ("existing_tenure", "Existing tenure", False), ("proposed_tenure", "Revised tenure", False),
    ("existing_maturity", "Existing maturity", False), ("revised_maturity", "Revised maturity", False),
    ("dpd", "Current DPD", False), ("signed_copy", "Signed copy", False), ("approver", "Approver", False),
    ("lms_check", "LMS check", False)]


def _lms_check(loan: LoanAccount, impl_day: Optional[date], revised_maturity: Optional[date]) -> str:
    """Has the latest LMS data picked up the change? Judged on the maturity (Emi_End_Date) the LMS now reports."""
    if impl_day and loan.data_as_of_date <= impl_day:
        return "Awaiting LMS data after implementation"
    if revised_maturity and loan.maturity_date != revised_maturity:
        return f"Maturity differs: LMS {loan.maturity_date:%d-%m-%Y}, approved {revised_maturity:%d-%m-%Y}"
    return "Matches approved maturity"


def _implemented_row(t, impl_at: datetime) -> dict[str, Any]:
    sim, e, p, loan = t[0], t[1], t[2], t[3]
    impl_day = impl_at.date() if impl_at else None
    signed = sim.signed_acceptances[-1] if sim.signed_acceptances else None
    return {
        **_row(t), "implemented_on": impl_day.isoformat() if impl_day else None,
        "implementation_reference": t[7].implementation_reference,
        "existing_maturity": e.maturity_date.isoformat() if e.maturity_date else None,
        "revised_maturity": p.maturity_date.isoformat() if p.maturity_date else None,
        "signed_copy": ("Yes" + (f", signed {signed.signed_on:%d-%m-%Y}" if signed.signed_on else "")) if signed else "No",
        "lms_check": _lms_check(loan, impl_day, p.maturity_date),
    }


GROUP_REPORTS: dict[str, tuple[str, str]] = {
    "BRANCH_PERFORMANCE": ("branch", "Branch"),
    "PRODUCT_PERFORMANCE": ("product", "Product"),
    "SCHEME_PORTFOLIO": ("scheme", "Scheme"),
}
GROUP_COLS: list[Column] = [("group", "Group", False), ("cases", "Cases", False),
    ("rescheduling", "Rescheduling", False), ("restructuring", "Restructuring", False),
    ("approved", "Approved", False), ("pending", "Pending", False), ("existing_pos", "Existing POS", True),
    ("revised_pos", "Revised POS", True), ("overdue_capitalised", "Capitalised", True),
    ("emi_reduction", "Total EMI reduction", True), ("additional_interest", "Total addl. interest", True)]

REPORT_TITLES = {
    "RESCHEDULING_REGISTER": "Rescheduling Register", "RESTRUCTURING_REGISTER": "Restructuring Register",
    "PENDING_APPROVAL": "Pending Approval Register", "APPROVED_CASES": "Approved Cases Register",
    "EMI_REDUCTION": "EMI Reduction Report", "ADDITIONAL_INTEREST": "Additional Interest Impact Report",
    "BRANCH_PERFORMANCE": "Branch-wise Performance", "PRODUCT_PERFORMANCE": "Product-wise Performance",
    "BORROWER_BENEFIT": "Borrower Benefit Analysis", "SCHEME_PORTFOLIO": "Scheme-wise Portfolio Report",
    "IMPLEMENTED_REGISTER": "Restructured / Rescheduled Accounts Register",
    "REPAYMENT_SCHEDULES": "Proposed Repayment Schedules",
}
# Reports with one row per instalment: Excel only (a PDF of thousands of rows is of no use), larger export cap.
SCHEDULE_REPORTS = {"REPAYMENT_SCHEDULES"}

SCHEDULE_COLS: list[Column] = [
    ("simulation_ref", "Proposal ref", False), ("batch_ref", "Bulk run", False),
    ("loan_account_number", "Loan A/c", False), ("customer_name", "Borrower", False), ("branch", "Branch", False),
    ("product", "Product", False), ("scheme_type", "Scheme type", False), ("scheme", "Scheme", False),
    ("status", "Status", False), ("schedule", "Schedule", False), ("instalment_no", "Inst. no", False),
    ("due_date", "Due date", False), ("opening_principal", "Opening principal", True), ("emi", "EMI", True),
    ("principal_component", "Principal", True), ("interest_component", "Interest", True),
    ("closing_principal", "Closing principal", True)]


def run_report(db: Session, code: str, f: ReportFilters, scope_branch: Optional[list[int]],
               page: int = 1, page_size: int = 50, paginate: bool = True) -> dict[str, Any]:
    if code not in REPORT_TITLES:
        raise AppError("Unknown report", "UNKNOWN_REPORT", 404)
    if code == "RESCHEDULING_REGISTER":
        f.scheme_type = ["RESCHEDULING"]
    if code == "RESTRUCTURING_REGISTER":
        f.scheme_type = ["RESTRUCTURING"]
    if code == "IMPLEMENTED_REGISTER":
        return _implemented_register(db, f, scope_branch, page, page_size, paginate)
    if code == "REPAYMENT_SCHEDULES":
        return _schedules(db, f, scope_branch, page, page_size, paginate)
    q = _base(f, scope_branch)
    if code == "PENDING_APPROVAL":
        q = q.where(ApprovalWorkflow.current_status.in_(PENDING))
    if code == "APPROVED_CASES":
        q = q.where(ApprovalWorkflow.current_status.in_(APPROVED))

    if code in GROUP_REPORTS:
        key, label = GROUP_REPORTS[code]
        groups: dict[str, dict[str, Any]] = defaultdict(lambda: {
            "cases": 0, "rescheduling": 0, "restructuring": 0, "approved": 0, "pending": 0,
            "existing_pos": Decimal(0), "revised_pos": Decimal(0), "overdue_capitalised": Decimal(0),
            "emi_reduction": Decimal(0), "additional_interest": Decimal(0)})
        for t in db.execute(q).all():
            r = _row(t)
            g = groups[r[key]]
            g["cases"] += 1
            g["rescheduling" if r["scheme_type"] == "RESCHEDULING" else "restructuring"] += 1
            g["approved"] += r["status"] in APPROVED
            g["pending"] += r["status"] in PENDING
            for m in ("existing_pos", "revised_pos", "overdue_capitalised", "emi_reduction", "additional_interest"):
                g[m] += r[m]
        rows = [{"group": k, **v} for k, v in sorted(groups.items())]
        cols = [(c if c[0] != "group" else ("group", label, False)) for c in GROUP_COLS]
        return {"code": code, "title": REPORT_TITLES[code], "columns": _cols(cols), "rows": _ser(rows),
                "total": len(rows), "page": 1, "page_size": len(rows)}

    total = db.scalar(select(func.count()).select_from(q.order_by(None).subquery()))
    if paginate:
        q = q.limit(page_size).offset((page - 1) * page_size)
    rows = [_row(t) for t in db.execute(q).all()]
    return {"code": code, "title": REPORT_TITLES[code], "columns": _cols(DETAIL_COLS[code]),
            "rows": _ser(rows), "total": total, "page": page, "page_size": page_size}


def _implemented_register(db: Session, f: ReportFilters, scope_branch: Optional[list[int]],
                          page: int, page_size: int, paginate: bool) -> dict[str, Any]:
    """From / To filter the implementation date here, not the date the proposal was created."""
    date_from, date_to = f.date_from, f.date_to
    f = ReportFilters(**{**f.__dict__, "date_from": None, "date_to": None, "status": None})
    impl = (select(ApprovalHistory.workflow_id, func.max(ApprovalHistory.acted_at).label("at"))
            .where(ApprovalHistory.action == "IMPLEMENT").group_by(ApprovalHistory.workflow_id).subquery())
    q = (_base(f, scope_branch).add_columns(impl.c.at)
         .join(impl, impl.c.workflow_id == ApprovalWorkflow.id)
         .where(ApprovalWorkflow.current_status == "IMPLEMENTED"))
    if date_from:
        q = q.where(impl.c.at >= datetime.combine(date_from, time.min, tzinfo=timezone.utc))
    if date_to:
        q = q.where(impl.c.at < datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=timezone.utc))
    q = q.order_by(None).order_by(impl.c.at.desc(), Simulation.id.desc())
    total = db.scalar(select(func.count()).select_from(q.order_by(None).subquery()))
    if paginate:
        q = q.limit(page_size).offset((page - 1) * page_size)
    rows = [_implemented_row(t[:-1], t[-1]) for t in db.execute(q).all()]
    return {"code": "IMPLEMENTED_REGISTER", "title": REPORT_TITLES["IMPLEMENTED_REGISTER"],
            "columns": _cols(IMPLEMENTED_COLS), "rows": _ser(rows), "total": total, "page": page, "page_size": page_size}


def _schedules(db: Session, f: ReportFilters, scope_branch: Optional[list[int]],
               page: int, page_size: int, paginate: bool) -> dict[str, Any]:
    """Every instalment of the filtered proposals' proposed schedules (and, with include_existing, of the current
    loan's schedule too): one row per instalment, proposal by proposal. Only saved proposals have stored schedules."""
    S = ProposedRepaymentSchedule
    scenarios = ["EXISTING", "PROPOSED"] if f.include_existing else ["PROPOSED"]
    q = (_base(f, scope_branch).add_columns(S, SimulationBatch.batch_ref)
         .options(undefer(S.report_instalment_no))
         .join(S, and_(S.simulation_id == Simulation.id, S.scenario.in_(scenarios)))
         .outerjoin(SimulationBatch, SimulationBatch.id == Simulation.batch_id)
         .order_by(None).order_by(Simulation.created_at.desc(), Simulation.id.desc(), S.scenario, S.instalment_no))
    total = db.scalar(select(func.count()).select_from(q.order_by(None).subquery()))
    if paginate:
        q = q.limit(page_size).offset((page - 1) * page_size)
    rows = []
    for t in db.execute(q).all():
        base, s, batch_ref = _row(t[:12]), t[12], t[13]
        rows.append({k: base[k] for k in ("simulation_ref", "loan_account_number", "customer_name", "branch",
                                          "product", "scheme_type", "scheme", "status")}
                    | {"batch_ref": batch_ref, "schedule": "Existing" if s.scenario == "EXISTING" else "Proposed",
                       "instalment_no": s.report_instalment_no, "due_date": s.due_date.isoformat(),
                       "opening_principal": s.opening_principal, "emi": s.emi,
                       "principal_component": s.principal_component, "interest_component": s.interest_component,
                       "closing_principal": s.closing_principal})
    return {"code": "REPAYMENT_SCHEDULES", "title": REPORT_TITLES["REPAYMENT_SCHEDULES"],
            "columns": _cols(SCHEDULE_COLS), "rows": _ser(rows), "total": total, "page": page, "page_size": page_size}


def bulk_runs(db: Session, scope_branch: Optional[list[int]]) -> list[dict[str, Any]]:
    """Bulk simulation runs with at least one saved proposal the user may see, newest first (the report filter)."""
    q = (select(SimulationBatch.id, SimulationBatch.batch_ref, SimulationBatch.name, func.count(Simulation.id))
         .join(Simulation, Simulation.batch_id == SimulationBatch.id)
         .join(LoanAccount, LoanAccount.id == Simulation.loan_account_id)
         .where(Simulation.is_deleted.is_(False)))
    if scope_branch is not None:
        q = q.where(LoanAccount.branch_id.in_(scope_branch))
    q = q.group_by(SimulationBatch.id, SimulationBatch.batch_ref, SimulationBatch.name).order_by(SimulationBatch.id.desc())
    return [{"id": i, "batch_ref": ref, "name": name, "proposals": n} for i, ref, name, n in db.execute(q).all()]


def _cols(cols: list[Column]) -> list[dict]:
    return [{"key": k, "label": l, "money": m} for k, l, m in cols]


def _ser(rows: list[dict]) -> list[dict]:
    return [{k: (str(v) if isinstance(v, Decimal) else v) for k, v in r.items()} for r in rows]


# ----------------------------------------------------------------------------------------------- dashboard
# All counting and summing happens in the database (GROUP BY over a narrow, filtered "facts" subquery);
# only turnaround time, which needs a portable date difference, is averaged in Python over two columns.

STALE_APPROVAL_DAYS = 7
FUNNEL_STAGES = ("DRAFT", "SUBMITTED", "UNDER_REVIEW", "APPROVED", "COMMUNICATED", "IMPLEMENTED")
CENT = Decimal("0.01")

ACTION_ITEMS: list[tuple[str, str, str]] = [  # key, label, severity
    ("stale_approvals", f"Awaiting approval for more than {STALE_APPROVAL_DAYS} days", "warning"),
    ("awaiting_signed_copy", "Signed copy pending (communicated or already implemented)", "warning"),
    ("ready_to_implement", "Communicated to borrower, ready for LMS implementation", "info"),
    ("lms_mismatch", "Implemented, but LMS maturity differs from the approved maturity", "error"),
    ("drafts_with_violations", "Drafts with blocking policy violations", "warning"),
]


_NO_CASES = SimpleNamespace(cases=0, rescheduling=0, restructuring=0, pending=0, approved=0, rejected=0,
                            implemented=0, overdue=0, emi_relief=0, avg_tat=None)


class days_between(FunctionElement):
    """Days (fractional) from ``start`` to ``end``; NULL when either is NULL. Portable across our databases."""
    type = Float()
    inherit_cache = True


@compiles(days_between)
def _days_between_sqlite(element, compiler, **kw):
    start, end = (compiler.process(c, **kw) for c in element.clauses)
    return f"(julianday({end}) - julianday({start}))"


@compiles(days_between, "postgresql")
def _days_between_pg(element, compiler, **kw):
    start, end = (compiler.process(c, **kw) for c in element.clauses)
    return f"(EXTRACT(EPOCH FROM ({end} - {start})) / 86400.0)"


def _money(v: Any) -> str:
    return str(Decimal(str(v or 0)).quantize(CENT))


def _count_if(cond):
    return func.coalesce(func.sum(case((cond, 1), else_=0)), 0)


def _facts(f: ReportFilters, scope_branch: Optional[list[int]]):
    """One row per (filtered) proposal with only the columns the dashboard aggregates."""
    dpd = LoanAccount.current_dpd
    bucket = case(*[(dpd.between(lo, hi), name) for name, (lo, hi) in DPD_BUCKETS.items()], else_="90+")
    q = (select(Simulation.id.label("sim_id"), Simulation.scheme_type.label("scheme_type"),
                Simulation.simulation_ref.label("sim_ref"), Simulation.created_at.label("created_at"),
                LoanAccount.loan_account_number.label("lan"), Branch.id.label("branch_id"), Product.id.label("product_id"),
                E.emi.label("existing_emi"), P.emi.label("proposed_emi"),
                (P.total_future_interest - E.total_future_interest).label("additional_interest"),
                Simulation.has_blocking_violations.label("blocked"),
                extract("year", Simulation.created_at).label("yr"), extract("month", Simulation.created_at).label("mo"),
                ApprovalWorkflow.id.label("wf_id"), ApprovalWorkflow.current_status.label("status"),
                ApprovalWorkflow.submitted_at.label("submitted_at"), ApprovalWorkflow.decided_at.label("decided_at"),
                Branch.name.label("branch"), Branch.state.label("state"), Product.name.label("product"),
                bucket.label("dpd_bucket"), LoanAccount.data_as_of_date.label("lms_as_of"),
                LoanAccount.maturity_date.label("lms_maturity"), P.maturity_date.label("revised_maturity"),
                E.overdue_total.label("overdue"),
                case((E.emi > P.emi, E.emi - P.emi), else_=0).label("emi_relief"))
         .select_from(Simulation)
         .join(E, and_(E.simulation_id == Simulation.id, E.scenario == "EXISTING"))
         .join(P, and_(P.simulation_id == Simulation.id, P.scenario == "PROPOSED"))
         .join(LoanAccount, LoanAccount.id == Simulation.loan_account_id)
         .join(Branch, Branch.id == LoanAccount.branch_id)
         .join(Product, Product.id == LoanAccount.product_id)
         .join(ApprovalWorkflow, ApprovalWorkflow.simulation_id == Simulation.id)
         .where(Simulation.is_deleted.is_(False)))
    return _apply_filters(q, f, scope_branch).subquery("facts")


def _measures(fx) -> list:
    return [func.count().label("cases"),
            _count_if(fx.c.scheme_type == "RESCHEDULING").label("rescheduling"),
            _count_if(fx.c.scheme_type == "RESTRUCTURING").label("restructuring"),
            _count_if(fx.c.status.in_(PENDING)).label("pending"),
            _count_if(fx.c.status.in_(APPROVED)).label("approved"),
            _count_if(fx.c.status == "REJECTED").label("rejected"),
            _count_if(fx.c.status == "IMPLEMENTED").label("implemented"),
            func.coalesce(func.sum(fx.c.overdue), 0).label("overdue"),
            func.coalesce(func.sum(fx.c.emi_relief), 0).label("emi_relief"),
            # turnaround: (last) submission to approve/reject decision; AVG skips proposals not yet decided
            func.avg(days_between(fx.c.submitted_at, fx.c.decided_at)).label("avg_tat")]


def _shape(r: Any) -> dict[str, Any]:
    out = {k: int(getattr(r, k) or 0) for k in
           ("cases", "rescheduling", "restructuring", "pending", "approved", "rejected", "implemented")}
    decided = out["approved"] + out["rejected"]
    out["approval_rate"] = round(out["approved"] * 100 / decided, 1) if decided else None
    out["avg_tat_days"] = round(float(r.avg_tat), 1) if r.avg_tat is not None else None
    out["overdue"] = _money(r.overdue)
    out["emi_relief"] = _money(r.emi_relief)
    return out


def _summary(db: Session, fx) -> dict[str, Any]:
    return _shape(db.execute(select(*_measures(fx))).one())


@dataclass
class _Acc:
    """Measures for one group, summed from cube cells; reads like a _measures row for _shape."""
    cases: int = 0
    rescheduling: int = 0
    restructuring: int = 0
    pending: int = 0
    approved: int = 0
    rejected: int = 0
    implemented: int = 0
    overdue: Decimal = Decimal(0)
    emi_relief: Decimal = Decimal(0)
    tat_sum: float = 0.0
    tat_n: int = 0

    @property
    def avg_tat(self) -> Optional[float]:
        return self.tat_sum / self.tat_n if self.tat_n else None

    def add(self, c: Any) -> None:
        n = int(c.n)
        self.cases += n
        if c.scheme_type == "RESCHEDULING":
            self.rescheduling += n
        else:
            self.restructuring += n
        self.pending += n if c.status in PENDING else 0
        self.approved += n if c.status in APPROVED else 0
        self.rejected += n if c.status == "REJECTED" else 0
        self.implemented += n if c.status == "IMPLEMENTED" else 0
        self.overdue += Decimal(str(c.overdue or 0))
        self.emi_relief += Decimal(str(c.emi_relief or 0))
        self.tat_sum += float(c.tat_sum or 0)
        self.tat_n += int(c.tat_n or 0)


CUBE_DIMS = ("branch_id", "branch", "state", "product_id", "product", "dpd_bucket", "yr", "mo", "status", "scheme_type")


def _cube(db: Session, fx) -> list[Any]:
    """One pass over the facts, grouped by every dimension the dashboard breaks down by. All current-period
    breakdowns are rolled up from these cells, instead of one query (and one scan of the joins) each."""
    days = days_between(fx.c.submitted_at, fx.c.decided_at)
    dims = [fx.c[d] for d in CUBE_DIMS]
    return db.execute(select(*dims, func.count().label("n"), func.sum(fx.c.overdue).label("overdue"),
                             func.sum(fx.c.emi_relief).label("emi_relief"), func.sum(days).label("tat_sum"),
                             func.count(days).label("tat_n")).group_by(*dims)).all()


def _roll(cells: list[Any], key) -> dict[Any, _Acc]:
    out: dict[Any, _Acc] = defaultdict(_Acc)
    for c in cells:
        out[key(c)].add(c)
    return out


IMPACT_LIMIT = 500


def _impact(db: Session, fx) -> dict[str, Any]:
    """Per-proposal borrower trade-off (EMI cut vs extra lifetime interest), most recent first."""
    pct = case((fx.c.existing_emi > 0, (fx.c.existing_emi - fx.c.proposed_emi) * 100 / fx.c.existing_emi), else_=0)
    rows = db.execute(select(fx.c.sim_id, fx.c.sim_ref, fx.c.lan, fx.c.scheme_type, fx.c.status,
                             pct.label("pct"), fx.c.additional_interest)
                      .order_by(fx.c.created_at.desc(), fx.c.sim_id.desc()).limit(IMPACT_LIMIT)).all()
    return {"limit": IMPACT_LIMIT, "points": [
        {"id": r.sim_id, "ref": r.sim_ref, "loan_account_number": r.lan, "scheme_type": r.scheme_type,
         "status": r.status, "emi_reduction_pct": float(Decimal(str(r.pct or 0)).quantize(CENT)),
         "additional_interest": _money(r.additional_interest)} for r in rows]}


def _month_rows(rows: list[tuple[Any, Any, Any]]) -> list[dict[str, Any]]:
    """(year, month, measures) -> sorted 'YYYY-MM' rows without turnaround."""
    out = []
    for yr, mo, r in sorted((x for x in rows if x[0] is not None), key=lambda x: (int(x[0]), int(x[1]))):
        shaped = _shape(r)
        del shaped["avg_tat_days"]
        out.append({"month": f"{int(yr):04d}-{int(mo):02d}", **shaped})
    return out


def _monthly(db: Session, fx) -> list[dict[str, Any]]:
    rows = db.execute(select(fx.c.yr, fx.c.mo, *_measures(fx)).group_by(fx.c.yr, fx.c.mo)).all()
    return _month_rows([(r.yr, r.mo, r) for r in rows])


def _last_12_months(end: date) -> list[str]:
    """'YYYY-MM' for the 12 calendar months ending with ``end``'s month, oldest first."""
    n = end.year * 12 + end.month - 1
    return [f"{m // 12:04d}-{m % 12 + 1:02d}" for m in range(n - 11, n + 1)]


def _previous_period(f: ReportFilters) -> Optional[ReportFilters]:
    """The equally long period just before the selected one; None when no start date is selected."""
    if not f.date_from:
        return None
    end = f.date_to or date.today()
    length = (end - f.date_from).days + 1
    prev_to = f.date_from - timedelta(days=1)
    return replace(f, date_from=prev_to - timedelta(days=length - 1), date_to=prev_to)


ATTENTION_KEYS = tuple(k for k, _, _ in ACTION_ITEMS)
# The borrower-signed copy may arrive after LMS implementation; until it does, the proposal is "signed copy pending".
SIGNED_PENDING_STATES = ("COMMUNICATED", "IMPLEMENTED")


def _attention_conditions(fx) -> dict[str, Any]:
    """The action-centre rules as SQL conditions on the facts subquery: counted by the dashboard and
    used to list the matching proposals, so both always agree."""
    signed = exists().where(SignedAcceptance.simulation_id == fx.c.sim_id)
    stale_before = datetime.now(timezone.utc) - timedelta(days=STALE_APPROVAL_DAYS)
    implemented_at = (select(func.max(ApprovalHistory.acted_at))
                      .where(ApprovalHistory.workflow_id == fx.c.wf_id, ApprovalHistory.action == "IMPLEMENT")
                      .scalar_subquery())
    return {
        "stale_approvals": and_(fx.c.status.in_(PENDING), fx.c.submitted_at < stale_before),
        "awaiting_signed_copy": and_(fx.c.status.in_(SIGNED_PENDING_STATES), ~signed),
        "ready_to_implement": fx.c.status == "COMMUNICATED",
        # Same rule as _lms_check: only LMS data dated after the implementation day can disagree.
        "lms_mismatch": and_(fx.c.status == "IMPLEMENTED", fx.c.revised_maturity.is_not(None),
                             fx.c.lms_as_of > func.date(implemented_at), fx.c.lms_maturity != fx.c.revised_maturity),
        "drafts_with_violations": and_(fx.c.status == "DRAFT", fx.c.blocked.is_(True)),
    }


def attention_simulation_ids(key: str, scope_branch: Optional[list[int]]):
    """Subquery of the ids of proposals needing the given action-centre attention."""
    if key not in ATTENTION_KEYS:
        raise AppError("Unknown attention filter", "INVALID_FILTER", 422)
    fx = _facts(ReportFilters(), scope_branch)
    return select(fx.c.sim_id).where(_attention_conditions(fx)[key])


def last_action_is(action: str):
    """Condition: the proposal's latest workflow action is ``action`` (needs ApprovalWorkflow in the query)."""
    latest = (select(ApprovalHistory.action).where(ApprovalHistory.workflow_id == ApprovalWorkflow.id)
              .order_by(ApprovalHistory.id.desc()).limit(1).scalar_subquery())
    return latest == action


def _acted_at(action: Optional[str] = None):
    """When the proposal's workflow last saw ``action`` (any action when None); needs ApprovalWorkflow in the query."""
    q = select(func.max(ApprovalHistory.acted_at)).where(ApprovalHistory.workflow_id == ApprovalWorkflow.id)
    return (q.where(ApprovalHistory.action == action) if action else q).scalar_subquery()


def my_work(db: Session, user: User, scope_branch: Optional[list[int]]) -> list[dict[str, Any]]:
    """The signed-in user's own queues, by the permissions they hold. Each item's ``link`` holds the
    Proposals-list parameters that list exactly the counted proposals (same rules as its queue tabs).

    ``overdue`` counts those waiting in the queue longer than STALE_APPROVAL_DAYS, timed from the step that put
    them there; None for a queue without such a clock (drafts)."""
    perms = set(user.permission_codes)
    overdue_before = datetime.now(timezone.utc) - timedelta(days=STALE_APPROVAL_DAYS)
    base = (select(func.count()).select_from(Simulation)
            .join(ApprovalWorkflow, ApprovalWorkflow.simulation_id == Simulation.id)
            .join(LoanAccount, LoanAccount.id == Simulation.loan_account_id)
            .where(Simulation.is_deleted.is_(False)))
    if scope_branch is not None:
        base = base.where(LoanAccount.branch_id.in_(scope_branch))
    status = ApprovalWorkflow.current_status
    signed = exists().where(SignedAcceptance.simulation_id == Simulation.id)
    # (key, label, query, link, clock): the clock is when the proposal entered this queue
    items: list[tuple[str, str, Any, dict[str, str], Any]] = []
    if "simulation:create" in perms:
        mine = base.where(Simulation.created_by == user.id)
        items += [
            ("returned_to_me", "Returned to me for correction", mine.where(status == "DRAFT", last_action_is("RETURN")),
             {"mine": "true", "status": "DRAFT", "returned": "true"}, _acted_at()),
            ("my_drafts", "My drafts not yet submitted", mine.where(status == "DRAFT"), {"mine": "true", "status": "DRAFT"},
             None),
            ("my_to_communicate", "My approved proposals to communicate", mine.where(status == "APPROVED"),
             {"mine": "true", "status": "APPROVED"}, ApprovalWorkflow.decided_at),
            # same rule as the action centre's awaiting_signed_copy, limited to the user's own proposals
            ("my_signed_copy", "Signed copy to upload", mine.where(status.in_(SIGNED_PENDING_STATES), ~signed),
             {"mine": "true", "attention": "awaiting_signed_copy"}, _acted_at("COMMUNICATE")),
        ]
    if "workflow:check" in perms:
        items.append(("to_check", "Waiting for checking", base.where(status.in_(PENDING), ApprovalWorkflow.maker_id != user.id),
                      {"queue": "checker"}, ApprovalWorkflow.submitted_at))
    if "workflow:approve" in perms:
        items.append(("to_approve", "Ready for my approval",
                      base.where(status == "UNDER_REVIEW", ApprovalWorkflow.checker_verified.is_(True),
                                 ApprovalWorkflow.maker_id != user.id), {"queue": "approver"}, ApprovalWorkflow.submitted_at))
    if "workflow:implement" in perms:
        items.append(("to_implement", "Ready for LMS implementation", base.where(status == "COMMUNICATED"),
                      {"attention": "ready_to_implement"}, _acted_at("COMMUNICATE")))
    out = []
    for k, label, q, link, clock in items:
        count = int(db.scalar(q) or 0)
        overdue = None if clock is None else (int(db.scalar(q.where(clock < overdue_before)) or 0) if count else 0)
        out.append({"key": k, "label": label, "count": count, "overdue": overdue, "link": link})
    return out


def _actions(db: Session, fx) -> list[dict[str, Any]]:
    conds = _attention_conditions(fx)
    counts = db.execute(select(*[_count_if(conds[k]).label(k) for k in ATTENTION_KEYS])).one()._asdict()
    return [{"key": k, "label": label, "severity": sev, "count": int(counts[k] or 0)} for k, label, sev in ACTION_ITEMS]


def dashboard(db: Session, f: ReportFilters, scope_branch: Optional[list[int]]) -> dict[str, Any]:
    """Portfolio dashboard. Date filters select proposals by creation date; the action centre ignores them,
    since work that is due is due however old the proposal is."""
    if f.date_from and f.date_to and f.date_from > f.date_to:
        raise AppError("From date must not be after To date", "INVALID_FILTER", 422)
    fx = _facts(f, scope_branch)
    prev = _previous_period(f)
    cells = _cube(db, fx)
    current = _shape(_roll(cells, lambda c: None).get(None, _NO_CASES))
    status_counts = {k: v.cases for k, v in _roll(cells, lambda c: c.status).items()}
    dpd = _roll(cells, lambda c: c.dpd_bucket)

    def by_cases(key, named) -> list[dict[str, Any]]:
        rows = [{**named(k), **_shape(acc)} for k, acc in _roll(cells, key).items()]
        return sorted(rows, key=lambda r: (-r["cases"], r["name"] or ""))

    # KPI sparklines: always the 12 calendar months ending with the period's end, zero-filled.
    months = _last_12_months(f.date_to or date.today())
    first = date(int(months[0][:4]), int(months[0][5:]), 1)
    spark = {r["month"]: r for r in _monthly(db, _facts(replace(f, date_from=first), scope_branch))}
    empty = {k: v for k, v in _shape(_NO_CASES).items() if k != "avg_tat_days"}

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "period": {"date_from": f.date_from, "date_to": f.date_to,
                   "previous_from": prev.date_from if prev else None, "previous_to": prev.date_to if prev else None},
        "kpis": {"current": current, "previous": _summary(db, _facts(prev, scope_branch)) if prev else None},
        "pipeline": {"stages": [{"status": s, "count": status_counts.get(s, 0)} for s in FUNNEL_STAGES],
                     "rejected": status_counts.get("REJECTED", 0)},
        "actions": _actions(db, _facts(replace(f, date_from=None, date_to=None), scope_branch)),
        "dpd_distribution": [{"name": b, **_shape(dpd.get(b, _NO_CASES))} for b in DPD_BUCKETS],
        "branches": by_cases(lambda c: (c.branch_id, c.branch), lambda k: {"id": k[0], "name": k[1]}),
        "states": by_cases(lambda c: c.state, lambda k: {"name": k}),
        "products": by_cases(lambda c: (c.product_id, c.product), lambda k: {"id": k[0], "name": k[1]}),
        "impact": _impact(db, fx),
        "monthly_trend": _month_rows([(k[0], k[1], acc) for k, acc in _roll(cells, lambda c: (c.yr, c.mo)).items()]),
        "sparkline": [spark.get(m, {"month": m, **empty}) for m in months],
    }
