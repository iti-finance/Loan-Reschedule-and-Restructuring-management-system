"""Bulk (portfolio) simulation: select loans by criteria, run one or more schemes on each, review the
results, then save the chosen ones as ordinary DRAFT proposals and (optionally) submit them together.

Nothing here changes how a single proposal is calculated or approved: every loan is simulated with the
same engine call as the one-loan simulator, and a saved proposal is created by ``create_simulation``.
"""
import io
import logging
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Optional

from fastapi import Request
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.exceptions import AppError, Forbidden, NotFound
from app.engine.decimal_utils import add_months
from app.engine.simulate import run_scenario, serialise
from app.models import (
    Branch, LoanAccount, LoanOverdueComponent, SchemeVersion, Simulation, SimulationBatch, SimulationBatchItem, User,
)
from app.schemas import BatchCreate, BatchItemsAction, BatchParams, LoanCriteria, ProposalParams, SimulationCreate, \
    WorkflowAction
from app.services.audit import write_audit
from app.services.loans import IN_PROGRESS_STATUSES, get_loan, to_loan_state
from app.services.simulations import create_simulation, get_version, policy_of, to_proposal
from app.services.workflow import apply_action

log = logging.getLogger("lrrms.batch")

DPD_BUCKETS: dict[str, tuple[int, Optional[int]]] = {
    "0": (0, 0), "1-30": (1, 30), "31-60": (31, 60), "61-90": (61, 90), "90+": (91, None)}


def dpd_bucket(dpd: int) -> str:
    for k, (lo, hi) in DPD_BUCKETS.items():
        if dpd >= lo and (hi is None or dpd <= hi):
            return k
    return "0"


# ------------------------------------------------------------------ loan selection

def _overdue_total():
    return (select(func.coalesce(func.sum(LoanOverdueComponent.amount), 0))
            .where(LoanOverdueComponent.loan_account_id == LoanAccount.id).scalar_subquery())


def _pos_incl_od():
    """Total POS: future principal (Loan_Balance) + overdue principal (O_S_Principal)."""
    od_principal = (select(func.coalesce(func.sum(LoanOverdueComponent.amount), 0))
                    .where(LoanOverdueComponent.loan_account_id == LoanAccount.id,
                           LoanOverdueComponent.component_code == "OVERDUE_PRINCIPAL").scalar_subquery())
    return LoanAccount.principal_outstanding + od_principal


def _sims_exist(*conds):
    return (select(Simulation.id).where(Simulation.loan_account_id == LoanAccount.id,
                                        Simulation.is_deleted.is_(False), *conds).exists())


def _in(col, values: list[str]):
    """Case-insensitive match on a text column against a list of values."""
    return func.upper(func.trim(col)).in_([v.strip().upper() for v in values])


def criteria_query(c: LoanCriteria, scope: Optional[list[int]], today: Optional[date] = None):
    """SELECT of LoanAccount for the criteria. Branch scope always applies."""
    today = today or date.today()
    q = select(LoanAccount).where(LoanAccount.is_deleted.is_(False))
    if scope is not None:
        q = q.where(LoanAccount.branch_id.in_(scope))
    if c.loan_ids:
        q = q.where(LoanAccount.id.in_(c.loan_ids))
    if c.loan_numbers:
        q = q.where(func.upper(LoanAccount.loan_account_number).in_([n.strip().upper() for n in c.loan_numbers]))
    # POS criteria include overdue principal ("Minimum POS (Incld OD POS)" on the bulk simulation page)
    for col, lo, hi in ((_pos_incl_od(), c.pos_min, c.pos_max),
                        (LoanAccount.emi_amount, c.emi_min, c.emi_max),
                        (LoanAccount.current_dpd, c.dpd_min, c.dpd_max),
                        (LoanAccount.emis_paid, c.emis_paid_min, c.emis_paid_max),
                        (LoanAccount.emis_pending, c.emis_pending_min, c.emis_pending_max),
                        (LoanAccount.interest_rate, c.rate_min, c.rate_max)):
        if lo is not None:
            q = q.where(col >= lo)
        if hi is not None:
            q = q.where(col <= hi)
    if c.overdue_min is not None or c.overdue_max is not None:
        od = _overdue_total()
        if c.overdue_min is not None:
            q = q.where(od >= c.overdue_min)
        if c.overdue_max is not None:
            q = q.where(od <= c.overdue_max)
    if c.dpd_buckets:
        conds = []
        for b in c.dpd_buckets:
            lo, hi = DPD_BUCKETS[b]
            conds.append(LoanAccount.current_dpd.between(lo, hi) if hi is not None else LoanAccount.current_dpd >= lo)
        q = q.where(or_(*conds))
    # vintage: whole months since disbursement, compared as dates so it works on any database
    if c.vintage_min is not None:
        q = q.where(LoanAccount.disbursement_date <= add_months(today, -c.vintage_min))
    if c.vintage_max is not None:
        q = q.where(LoanAccount.disbursement_date > add_months(today, -(c.vintage_max + 1)))
    if c.states:
        q = q.where(LoanAccount.branch_id.in_(select(Branch.id).where(_in(Branch.state, c.states))))
    if c.branch_ids:
        q = q.where(LoanAccount.branch_id.in_(c.branch_ids))
    if c.product_ids:
        q = q.where(LoanAccount.product_id.in_(c.product_ids))
    for col, values in ((LoanAccount.manufacturer, c.manufacturers), (LoanAccount.vehicle_condition, c.vehicle_conditions),
                        (LoanAccount.npa_flag, c.npa_flags), (LoanAccount.npa_sub_class, c.npa_sub_classes),
                        (LoanAccount.nach_flag, c.nach_flags)):
        if values:
            q = q.where(_in(col, values))
    if c.exclude_in_progress:
        q = q.where(~_sims_exist(Simulation.status.in_(IN_PROGRESS_STATUSES)))
    # Relief is given only once per loan: loans already rescheduled or restructured are always left out.
    q = q.where(~_sims_exist(Simulation.status == "IMPLEMENTED"))
    if c.exclude_flagged:
        q = q.where(LoanAccount.emis_pending > 0, LoanAccount.principal_outstanding > 0)
    return q


def match_summary(db: Session, c: LoanCriteria, scope: Optional[list[int]], sample: int = 50) -> dict[str, Any]:
    """How many loans the criteria select, their total POS / overdue and DPD mix, plus the first few."""
    base = criteria_query(c, scope).subquery()
    od = (select(LoanOverdueComponent.loan_account_id, func.sum(LoanOverdueComponent.amount).label("od"))
          .group_by(LoanOverdueComponent.loan_account_id).subquery())
    row = db.execute(select(func.count(base.c.id), func.coalesce(func.sum(base.c.principal_outstanding), 0),
                            func.coalesce(func.sum(od.c.od), 0))
                     .select_from(base).outerjoin(od, od.c.loan_account_id == base.c.id)).one()
    mix = Counter({k: 0 for k in DPD_BUCKETS})
    for dpd, n in db.execute(select(base.c.current_dpd, func.count()).group_by(base.c.current_dpd)).all():
        mix[dpd_bucket(dpd)] += n
    loans = db.scalars(criteria_query(c, scope).order_by(LoanAccount.current_dpd.desc(), LoanAccount.id)
                       .limit(sample)).unique().all()
    return {
        "count": row[0], "total_pos": str(Decimal(row[1]).quantize(Decimal("0.01"))),
        "total_overdue": str(Decimal(row[2]).quantize(Decimal("0.01"))),
        "dpd_mix": dict(mix), "limit": settings.MAX_BATCH_LOANS, "exceeds_limit": row[0] > settings.MAX_BATCH_LOANS,
        "sample": [_loan_brief(x) for x in loans],
    }


def _loan_brief(x: LoanAccount) -> dict[str, Any]:
    return {"id": x.id, "loan_account_number": x.loan_account_number, "customer_name": x.borrower.name,
            "branch": x.branch.name, "state": x.branch.state, "product": x.product.code,
            "current_dpd": x.current_dpd, "principal_outstanding": str(x.principal_outstanding),
            "emi_amount": str(x.emi_amount), "emis_pending": x.emis_pending}


def filter_options(db: Session, scope: Optional[list[int]]) -> dict[str, list[str]]:
    """Distinct values present in the loan book, for the criteria dropdowns (never a hard-coded list)."""
    out: dict[str, list[str]] = {}
    for key, col in (("manufacturers", LoanAccount.manufacturer), ("vehicle_conditions", LoanAccount.vehicle_condition),
                     ("npa_flags", LoanAccount.npa_flag), ("npa_sub_classes", LoanAccount.npa_sub_class),
                     ("nach_flags", LoanAccount.nach_flag)):
        q = select(col).where(LoanAccount.is_deleted.is_(False), col.is_not(None), func.trim(col) != "").distinct()
        if scope is not None:
            q = q.where(LoanAccount.branch_id.in_(scope))
        out[key] = sorted({v.strip() for v in db.scalars(q).all() if v and v.strip()}, key=str.casefold)
    return out


# ------------------------------------------------------------------ parameters

def _rupee(v: Decimal) -> Decimal:
    return v.quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def resolve_params(t: BatchParams, loan: LoanAccount) -> ProposalParams:
    """Turn the batch template into this loan's ProposalParams (percentages of its current EMI become rupees)."""
    emi = Decimal(loan.emi_amount)
    pct = lambda p: _rupee(emi * p / Decimal(100)) if p is not None else None  # noqa: E731
    m = t.tenure_mode
    p: dict[str, Any] = {"tenure_mode": m, "next_due_date": t.next_due_date}
    if m == "ADDITIONAL_TENURE":
        p["additional_tenure"] = t.additional_tenure
    elif m == "PROPOSED_EMI":
        p["proposed_emi"] = pct(t.proposed_emi_pct)
    elif m == "MATURITY_DATE":
        p["proposed_maturity_date"] = t.proposed_maturity_date or add_months(loan.maturity_date, t.maturity_extension_months)
    elif m == "REDUCED_EMI_PERIOD":
        p["reduced_emi"], p["reduced_emi_months"] = pct(t.reduced_emi_pct), t.reduced_emi_months
        p["moratorium_months"] = t.moratorium_months   # optional: months without EMI before the reduced period
        p["emi_after_basis"] = t.emi_after_basis or "CONTRACTUAL"
        if t.emi_after_basis == "RECALCULATED":
            p["additional_tenure"] = t.additional_tenure
        if t.emi_after_basis == "CUSTOM":
            p["proposed_emi"] = pct(t.proposed_emi_pct)
    elif m == "MORATORIUM":
        p["moratorium_months"] = t.moratorium_months
        p["moratorium_emi_basis"] = t.moratorium_emi_basis or "RECALCULATED"
        p["additional_tenure"] = t.additional_tenure
        if t.moratorium_emi_basis == "CUSTOM":
            p["proposed_emi"] = pct(t.proposed_emi_pct)
    return ProposalParams(**p)


# ------------------------------------------------------------------ create and run

def _next_ref(db: Session) -> str:
    today = date.today().strftime("%d%m%Y")   # BAT-DDMMYYYY-00001
    n = db.scalar(select(func.count(SimulationBatch.id)).where(SimulationBatch.batch_ref.like(f"BAT-{today}-%"))) or 0
    return f"BAT-{today}-{n + 1:05d}"


def create_batch(db: Session, data: BatchCreate, user: User, scope: Optional[list[int]]) -> SimulationBatch:
    for vid in data.scheme_version_ids:
        get_version(db, vid)   # each must be an active version of an active scheme
    ids = list(db.scalars(criteria_query(data.criteria, scope).with_only_columns(LoanAccount.id)
                          .order_by(LoanAccount.id)).all())
    if not ids:
        raise AppError("No loans match the criteria", "NO_LOANS", 422)
    if len(ids) > settings.MAX_BATCH_LOANS:
        raise AppError(f"{len(ids)} loans match; a batch can cover at most {settings.MAX_BATCH_LOANS}. "
                       "Narrow the criteria.", "BATCH_TOO_LARGE", 422)
    batch = SimulationBatch(
        batch_ref=_next_ref(db), name=(data.name or "").strip() or None, status="QUEUED",
        criteria=data.criteria.model_dump(mode="json", exclude_defaults=True), scheme_mode=data.scheme_mode,
        scheme_version_ids=data.scheme_version_ids, params=data.params.model_dump(mode="json", exclude_none=True),
        loan_ids=ids, total_loans=len(ids), created_by=user.id)
    db.add(batch)
    db.flush()
    return batch


def _facts(loan: LoanAccount) -> dict[str, Any]:
    return {"loan_account_id": loan.id, "loan_account_number": loan.loan_account_number,
            "customer_name": loan.borrower.name, "branch_id": loan.branch_id, "branch_name": loan.branch.name,
            "state": loan.branch.state, "product_code": loan.product.code, "current_dpd": loan.current_dpd,
            "principal_outstanding": loan.principal_outstanding,
            "overdue_total": sum((Decimal(c.amount) for c in loan.overdue_components), Decimal(0)),
            "loan_updated_at": loan.updated_at, "data_as_of_date": loan.data_as_of_date}


def _attempt(loan: LoanAccount, state, version: SchemeVersion, template: BatchParams, today: date) -> dict[str, Any]:
    """One scheme on one loan -> item fields (outcome, reasons, key figures)."""
    tag = f"{version.scheme.name} v{version.version_no}"
    try:
        params = resolve_params(template, loan)
        res = run_scenario(state, policy_of(version), to_proposal(params, today))
    except Exception as exc:   # a bad input for one loan never stops the batch
        return {"scheme_version_id": version.id, "outcome": "ERROR", "params": None,
                "reasons": [{"code": getattr(exc, "code", "ERROR"), "message": getattr(exc, "message", str(exc)),
                             "scheme": tag}]}
    e, p = res["existing"], res["proposed"]
    blocking = [v for v in p.violations if v.severity == "ERROR"]
    return {
        "scheme_version_id": version.id, "outcome": "INELIGIBLE" if blocking else "ELIGIBLE",
        "params": params.model_dump(mode="json"),
        "reasons": [{"code": v.code, "message": v.message, "scheme": tag, "severity": v.severity} for v in p.violations],
        "existing_emi": e.emi, "proposed_emi": p.emi, "emi_after_period": p.emi_after_period,
        "existing_tenure": e.remaining_tenure, "proposed_tenure": p.remaining_tenure,
        "additional_interest": p.total_future_interest - e.total_future_interest,
        "overdue_capitalised": p.overdue_capitalised, "processing_fee": p.processing_fee,
        "proposed_maturity_date": p.maturity_date,
    }


def simulate_loan(loan: LoanAccount, versions: list[SchemeVersion], mode: str, template: BatchParams,
                  today: Optional[date] = None) -> list[dict[str, Any]]:
    """Item rows for one loan: one per scheme (SINGLE / COMPARE), or the first eligible scheme (AUTO)."""
    today = today or date.today()
    facts = _facts(loan)
    try:
        state = to_loan_state(loan)
    except AppError as exc:   # loan data flags (zero balance, no future EMIs...)
        return [{**facts, "scheme_version_id": None, "outcome": "INELIGIBLE", "params": None,
                 "reasons": [{"code": "LOAN_DATA_FLAG", "message": exc.message, "scheme": None}]}]
    if mode != "AUTO":
        return [{**facts, **_attempt(loan, state, v, template, today)} for v in versions]
    tried: list[dict[str, Any]] = []
    for v in versions:
        r = _attempt(loan, state, v, template, today)
        if r["outcome"] == "ELIGIBLE":
            r["reasons"] = [x for t in tried for x in t["reasons"]] + r["reasons"]   # why earlier schemes were passed over
            return [{**facts, **r}]
        tried.append(r)
    worst = "ERROR" if all(t["outcome"] == "ERROR" for t in tried) else "INELIGIBLE"
    return [{**facts, "scheme_version_id": None, "outcome": worst, "params": None,
             "reasons": [x for t in tried for x in t["reasons"]]}]


def run_batch(batch_id: int) -> None:
    """Background task: simulate every loan of the batch in chunks, committing progress after each chunk."""
    db = SessionLocal()
    try:
        batch = db.get(SimulationBatch, batch_id)
        if not batch or batch.status not in ("QUEUED", "RUNNING"):
            return
        batch.status, batch.started_at = "RUNNING", datetime.now(timezone.utc)
        db.commit()
        versions = [db.get(SchemeVersion, v) for v in batch.scheme_version_ids]
        template = BatchParams(**batch.params)
        today = date.today()
        ids = batch.loan_ids
        size = max(1, settings.BATCH_CHUNK_SIZE)
        for start in range(batch.processed_loans, len(ids), size):
            chunk = ids[start:start + size]
            loans = db.scalars(select(LoanAccount).where(LoanAccount.id.in_(chunk))
                               .options(selectinload(LoanAccount.schedule_rows))).unique().all()
            for loan in loans:
                if loan.is_deleted:
                    continue
                for row in simulate_loan(loan, versions, batch.scheme_mode, template, today):
                    db.add(SimulationBatchItem(batch_id=batch.id, **row))
            batch.processed_loans = start + len(chunk)
            db.commit()
        _recount(db, batch)
        batch.status, batch.finished_at = "COMPLETED", datetime.now(timezone.utc)
        db.commit()
    except Exception as exc:
        db.rollback()
        log.exception("Bulk simulation %s failed", batch_id)
        batch = db.get(SimulationBatch, batch_id)
        if batch:
            batch.status, batch.error_message = "FAILED", str(exc)[:500]
            batch.finished_at = datetime.now(timezone.utc)
            db.commit()
    finally:
        db.close()


def _recount(db: Session, batch: SimulationBatch) -> None:
    """Outcome counts are per loan: a loan counts as eligible when at least one scheme applies to it."""
    per_loan: dict[int, set[str]] = defaultdict(set)
    for loan_id, outcome in db.execute(select(SimulationBatchItem.loan_account_id, SimulationBatchItem.outcome)
                                       .where(SimulationBatchItem.batch_id == batch.id)).all():
        per_loan[loan_id].add(outcome)
    batch.eligible_count = sum(1 for s in per_loan.values() if "ELIGIBLE" in s)
    batch.ineligible_count = sum(1 for s in per_loan.values() if "ELIGIBLE" not in s and "INELIGIBLE" in s)
    batch.error_count = sum(1 for s in per_loan.values() if s == {"ERROR"})


# ------------------------------------------------------------------ reading

def get_batch(db: Session, batch_id: int, user: User, scope: Optional[list[int]]) -> SimulationBatch:
    b = db.get(SimulationBatch, batch_id)
    # branch users see only their own batches: someone else's may cover other branches
    if not b or (scope is not None and b.created_by != user.id):
        raise NotFound("Bulk simulation")
    return b


def _versions_info(db: Session, ids: list[int]) -> list[dict[str, Any]]:
    out = []
    for vid in ids:
        v = db.get(SchemeVersion, vid)
        if v:
            out.append({"id": v.id, "scheme_name": v.scheme.name, "scheme_type": v.scheme.scheme_type,
                        "version_no": v.version_no})
    return out


def batch_out(db: Session, b: SimulationBatch) -> dict[str, Any]:
    saved = db.scalar(select(func.count(SimulationBatchItem.id)).where(
        SimulationBatchItem.batch_id == b.id, SimulationBatchItem.simulation_id.is_not(None))) or 0
    return {
        "id": b.id, "batch_ref": b.batch_ref, "name": b.name, "status": b.status, "criteria": b.criteria,
        "scheme_mode": b.scheme_mode, "schemes": _versions_info(db, b.scheme_version_ids), "params": b.params,
        "total_loans": b.total_loans, "processed_loans": b.processed_loans, "eligible_count": b.eligible_count,
        "ineligible_count": b.ineligible_count, "error_count": b.error_count, "saved_count": saved,
        "error_message": b.error_message, "created_by": b.creator.full_name, "created_by_id": b.created_by,
        "created_at": b.created_at.isoformat() if b.created_at else None,
        "started_at": b.started_at.isoformat() if b.started_at else None,
        "finished_at": b.finished_at.isoformat() if b.finished_at else None,
    }


def _s(v) -> Optional[str]:
    return None if v is None else str(v)


def item_out(i: SimulationBatchItem, sims: Optional[dict[int, Simulation]] = None) -> dict[str, Any]:
    sim = (sims or {}).get(i.simulation_id) if i.simulation_id else None
    return {
        "id": i.id, "loan_account_id": i.loan_account_id, "loan_account_number": i.loan_account_number,
        "customer_name": i.customer_name, "branch": i.branch_name, "state": i.state, "product": i.product_code,
        "current_dpd": i.current_dpd, "dpd_bucket": dpd_bucket(i.current_dpd),
        "principal_outstanding": _s(i.principal_outstanding), "overdue_total": _s(i.overdue_total),
        "scheme_version_id": i.scheme_version_id,
        "scheme_name": i.scheme_version.scheme.name if i.scheme_version else None,
        "scheme_type": i.scheme_version.scheme.scheme_type if i.scheme_version else None,
        "scheme_version_no": i.scheme_version.version_no if i.scheme_version else None,
        "outcome": i.outcome, "reasons": i.reasons, "params": i.params,
        "existing_emi": _s(i.existing_emi), "proposed_emi": _s(i.proposed_emi),
        "emi_after_period": _s(i.emi_after_period),
        "existing_tenure": i.existing_tenure, "proposed_tenure": i.proposed_tenure,
        "additional_interest": _s(i.additional_interest), "overdue_capitalised": _s(i.overdue_capitalised),
        "processing_fee": _s(i.processing_fee),
        "proposed_maturity_date": i.proposed_maturity_date.isoformat() if i.proposed_maturity_date else None,
        "simulation_id": i.simulation_id, "simulation_ref": sim.simulation_ref if sim else None,
        "simulation_status": (sim.workflow.current_status if sim and sim.workflow else None),
        "promote_note": i.promote_note,
    }


def items_query(b: SimulationBatch, scope: Optional[list[int]], outcome: Optional[str] = None,
                search: Optional[str] = None, dpd: Optional[list[str]] = None,
                scheme_version_id: Optional[list[int]] = None, saved: Optional[bool] = None,
                reason: Optional[str] = None, branch: Optional[list[str]] = None):
    """List filters (dpd, scheme_version_id, branch) keep an item matching any of their values."""
    q = select(SimulationBatchItem).where(SimulationBatchItem.batch_id == b.id)
    if scope is not None:
        q = q.where(SimulationBatchItem.branch_id.in_(scope))
    if branch:
        q = q.where(SimulationBatchItem.branch_name.in_(branch))
    if outcome:
        q = q.where(SimulationBatchItem.outcome == outcome)
    if search:
        like = f"%{search.strip()}%"
        q = q.where(or_(SimulationBatchItem.loan_account_number.ilike(like), SimulationBatchItem.customer_name.ilike(like)))
    if dpd:
        if any(d not in DPD_BUCKETS for d in dpd):
            raise AppError("Invalid DPD bucket", "INVALID_FILTER", 422)
        ranges = []
        for d in dpd:
            lo, hi = DPD_BUCKETS[d]
            ranges.append(SimulationBatchItem.current_dpd >= lo if hi is None
                          else SimulationBatchItem.current_dpd.between(lo, hi))
        q = q.where(or_(*ranges))
    if scheme_version_id:
        q = q.where(SimulationBatchItem.scheme_version_id.in_(scheme_version_id))
    if saved is not None:
        q = q.where(SimulationBatchItem.simulation_id.is_not(None) if saved else SimulationBatchItem.simulation_id.is_(None))
    if reason:   # JSON text search keeps this portable (SQLite tests, PostgreSQL)
        from sqlalchemy import String, cast
        q = q.where(cast(SimulationBatchItem.reasons, String).like(f'%"{reason}"%'))
    return q.order_by(SimulationBatchItem.loan_account_number, SimulationBatchItem.id)


def sims_for(db: Session, items: list[SimulationBatchItem]) -> dict[int, Simulation]:
    ids = [i.simulation_id for i in items if i.simulation_id]
    return {s.id: s for s in db.scalars(select(Simulation).where(Simulation.id.in_(ids))).unique().all()} if ids else {}


def summary(db: Session, b: SimulationBatch, scope: Optional[list[int]]) -> dict[str, Any]:
    items = db.scalars(items_query(b, scope)).unique().all()
    D0 = Decimal(0)
    elig = [i for i in items if i.outcome == "ELIGIBLE"]
    per_loan: dict[int, list[SimulationBatchItem]] = defaultdict(list)
    for i in items:
        per_loan[i.loan_account_id].append(i)

    def loan_outcome(rows):
        outs = {r.outcome for r in rows}
        return "ELIGIBLE" if "ELIGIBLE" in outs else "INELIGIBLE" if "INELIGIBLE" in outs else "ERROR"

    by_dpd = {k: Counter() for k in DPD_BUCKETS}
    by_branch: dict[str, Counter] = defaultdict(Counter)
    for rows in per_loan.values():
        o = loan_outcome(rows)
        by_dpd[dpd_bucket(rows[0].current_dpd)][o] += 1
        by_branch[rows[0].branch_name][o] += 1
    reasons: Counter = Counter()   # keyed by (outcome, code): rule refusals and calculation errors kept apart
    labels: dict[tuple[str, str], str] = {}
    for i in items:
        if i.outcome == "ELIGIBLE":
            continue
        for r in i.reasons or []:
            if r.get("severity", "ERROR") == "ERROR":
                key = (i.outcome, r["code"])
                reasons[key] += 1
                labels.setdefault(key, r["message"])
    drafts = 0
    saved_ids = [i.simulation_id for i in items if i.simulation_id]
    if saved_ids:
        drafts = db.scalar(select(func.count()).select_from(Simulation).where(
            Simulation.id.in_(saved_ids), Simulation.is_deleted.is_(False), Simulation.status == "DRAFT")) or 0
    per_scheme = []
    for v in _versions_info(db, b.scheme_version_ids):
        rows = [i for i in items if i.scheme_version_id == v["id"]]
        ok = [i for i in rows if i.outcome == "ELIGIBLE"]
        per_scheme.append({**v, "eligible": len(ok), "ineligible": sum(1 for i in rows if i.outcome == "INELIGIBLE"),
                           "error": sum(1 for i in rows if i.outcome == "ERROR"),
                           "existing_emi": str(sum((i.existing_emi or D0 for i in ok), D0)),
                           "proposed_emi": str(sum((i.proposed_emi or D0 for i in ok), D0)),
                           "additional_interest": str(sum((i.additional_interest or D0 for i in ok), D0)),
                           "overdue_capitalised": str(sum((i.overdue_capitalised or D0 for i in ok), D0))})
    elig_loans = {i.loan_account_id: i for i in elig}
    return {
        "loans": len(per_loan),
        "eligible_loans": sum(1 for r in per_loan.values() if loan_outcome(r) == "ELIGIBLE"),
        "ineligible_loans": sum(1 for r in per_loan.values() if loan_outcome(r) == "INELIGIBLE"),
        "error_loans": sum(1 for r in per_loan.values() if loan_outcome(r) == "ERROR"),
        "saved": sum(1 for i in items if i.simulation_id),
        "total_pos": str(sum((r[0].principal_outstanding for r in per_loan.values()), D0)),
        "eligible_pos": str(sum((i.principal_outstanding for i in elig_loans.values()), D0)),
        "total_overdue": str(sum((r[0].overdue_total or D0 for r in per_loan.values()), D0)),
        "per_scheme": per_scheme,
        "by_dpd": [{"bucket": k, **{o: c[o] for o in ("ELIGIBLE", "INELIGIBLE", "ERROR")}} for k, c in by_dpd.items()],
        "by_branch": sorted(({"branch": k, **{o: c[o] for o in ("ELIGIBLE", "INELIGIBLE", "ERROR")}}
                             for k, c in by_branch.items()), key=lambda x: x["branch"]),
        "drafts": drafts,
        "top_reasons": [{"code": code, "outcome": outcome, "count": n, "title": REASON_TITLES.get(code, labels[(outcome, code)]),
                         "example": labels[(outcome, code)]}
                        for (outcome, code), n in reasons.most_common(12)],
    }


# Plain, figure-free titles for the summary: the stored message carries one loan's numbers, shown as an example.
REASON_TITLES = {
    "REDUCED_EMI_TOO_LOW": "Reduced EMI does not cover the first instalment's interest",
    "NEGATIVE_AMORTISATION": "EMI does not cover the interest (outstanding would grow)",
    "EMI_TOO_LOW": "EMI too low to repay the loan within the tenure",
    "INVALID_TENURE": "Tenure could not be worked out for this loan",
    "INVALID_EMI": "EMI could not be worked out for this loan",
    "INVALID_PERIOD": "Reduced-EMI or moratorium period does not fit the loan",
    "INVALID_PRINCIPAL": "Loan balance (POS) is missing or invalid",
    "INVALID_RATE": "Interest rate is missing or invalid",
    "MISSING_VALUE": "A required loan value is missing",
    "LOAN_DATA_FLAG": "Loan data does not allow a simulation",
    "SCHEME_NOT_YET_VALID": "Scheme is not yet valid",
    "SCHEME_EXPIRED": "Scheme validity has ended",
    "DPD_BELOW_MIN": "DPD below the scheme minimum",
    "DPD_ABOVE_MAX": "DPD above the scheme maximum",
    "PRODUCT_NOT_ELIGIBLE": "Product not covered by the scheme",
    "STATE_NOT_ELIGIBLE": "State not covered by the scheme",
    "BRANCH_NOT_ELIGIBLE": "Branch not covered by the scheme",
    "POS_BELOW_MIN": "Loan balance (POS) below the scheme minimum",
    "EMIS_PENDING_BELOW_MIN": "Too few EMIs left",
    "TENURE_BELOW_MIN": "Additional tenure below the scheme minimum",
    "TENURE_ABOVE_MAX": "Additional tenure above the scheme maximum",
    "TOTAL_TENURE_ABOVE_MAX": "Revised tenure above the scheme maximum",
    "EMI_BELOW_MIN": "EMI below the scheme minimum",
    "EMI_ABOVE_MAX": "EMI above the scheme maximum",
    "REDUCED_EMI_NOT_PERMITTED": "Scheme does not allow a reduced EMI",
    "REDUCED_PERIOD_ABOVE_MAX": "Reduced-EMI period above the scheme maximum",
    "REDUCED_EMI_BELOW_MIN": "Reduced EMI below the scheme minimum",
    "MORATORIUM_NOT_PERMITTED": "Scheme does not allow a moratorium",
    "MORATORIUM_ABOVE_MAX": "Moratorium above the scheme maximum",
    "EMI_NOT_REDUCED": "Proposal does not reduce the EMI",
    "NO_OVERDUE": "No overdue to capitalise",
    "ABOVE_APPROVAL_LIMIT": "Above the approval limit",
}


def item_preview(db: Session, item: SimulationBatchItem) -> dict[str, Any]:
    """Full result for one item, recomputed now from the live loan (with schedules)."""
    if not item.scheme_version_id or not item.params:
        raise AppError("This loan has no result to show: see the reasons", "NO_RESULT", 422)
    loan = get_loan(db, item.loan_account_id)
    v = get_version(db, item.scheme_version_id, require_active=False)
    res = run_scenario(to_loan_state(loan), policy_of(v), to_proposal(ProposalParams(**item.params)))
    s = serialise(res, True)
    return {"item": item_out(item, sims_for(db, [item])), "scheme_name": v.scheme.name, "version_no": v.version_no,
            "scheme_type": v.scheme.scheme_type, **s, "loan_changed": _loan_changed(loan, item)}


def _loan_changed(loan: LoanAccount, item: SimulationBatchItem) -> bool:
    if item.loan_updated_at is None or loan.updated_at is None:
        return False
    a, b = loan.updated_at, item.loan_updated_at
    if (a.tzinfo is None) != (b.tzinfo is None):   # SQLite returns naive datetimes
        a, b = a.replace(tzinfo=None), b.replace(tzinfo=None)
    return a > b


# ------------------------------------------------------------------ save as proposals / submit

def _chosen(db: Session, b: SimulationBatch, data: BatchItemsAction, scope: Optional[list[int]], *, saved: bool):
    q = items_query(b, scope, outcome="ELIGIBLE", saved=saved)
    if data.item_ids:
        q = q.where(SimulationBatchItem.id.in_(data.item_ids))
    elif not saved:
        q = q.where(SimulationBatchItem.promote_note.is_(None))   # "all eligible" skips ones already tried and refused
    return db.scalars(q.limit(settings.BATCH_ACTION_LIMIT)).unique().all(), q


def promote(db: Session, b: SimulationBatch, data: BatchItemsAction, user: User, scope: Optional[list[int]],
            request: Optional[Request] = None) -> dict[str, Any]:
    """Save eligible items as DRAFT proposals (one per loan), each re-simulated on the live loan."""
    if b.status != "COMPLETED":
        raise AppError("The bulk simulation has not finished", "INVALID_STATE", 409)
    if data.item_ids and len(data.item_ids) > settings.BATCH_ACTION_LIMIT:
        raise AppError(f"Save at most {settings.BATCH_ACTION_LIMIT} at a time", "TOO_MANY", 422)
    items, _ = _chosen(db, b, data, scope, saved=False)
    created, skipped = [], []
    loans_done = set(db.scalars(select(SimulationBatchItem.loan_account_id).where(
        SimulationBatchItem.batch_id == b.id, SimulationBatchItem.simulation_id.is_not(None))).all())
    for item in items:
        note = None
        if item.loan_account_id in loans_done:
            note = "A proposal was already saved for this loan from this bulk simulation"
        else:
            try:
                with db.begin_nested():
                    loan = get_loan(db, item.loan_account_id, scope)
                    if _loan_changed(loan, item):
                        raise AppError("Loan data changed after the bulk simulation ran; run it again", "STALE", 409)
                    busy = db.scalar(select(Simulation.simulation_ref).where(
                        Simulation.loan_account_id == loan.id, Simulation.is_deleted.is_(False),
                        Simulation.status.in_(IN_PROGRESS_STATUSES)).limit(1))
                    if busy:
                        raise AppError(f"Proposal {busy} is already in progress for this loan", "IN_PROGRESS", 409)
                    sim = create_simulation(db, SimulationCreate(loan_account_id=loan.id,
                                                                 scheme_version_id=item.scheme_version_id,
                                                                 params=ProposalParams(**item.params)), user, scope)
                    if sim.has_blocking_violations:   # live loan no longer qualifies
                        raise AppError("The loan no longer meets the scheme rules", "NOT_ELIGIBLE", 409)
                    sim.batch_id = b.id
                    item.simulation_id = sim.id
                    write_audit(db, "SIMULATION_CREATED", user, "simulation", sim.id,
                                new={"ref": sim.simulation_ref, "scheme_version_id": sim.scheme_version_id,
                                     "params": item.params, "batch": b.batch_ref}, request=request)
                    db.flush()
                loans_done.add(item.loan_account_id)
                created.append({"item_id": item.id, "simulation_id": sim.id, "simulation_ref": sim.simulation_ref,
                                "loan_account_number": item.loan_account_number})
                continue
            except Exception as exc:
                note = getattr(exc, "message", str(exc))
        item.promote_note = note
        skipped.append({"item_id": item.id, "loan_account_number": item.loan_account_number, "reason": note})
    db.flush()
    remaining = (db.scalar(select(func.count()).select_from(
        items_query(b, scope, outcome="ELIGIBLE", saved=False).where(SimulationBatchItem.promote_note.is_(None))
        .order_by(None).subquery())) or 0) if data.all_eligible else 0
    if created or skipped:
        write_audit(db, "BATCH_PROPOSALS_SAVED", user, "simulation_batch", b.id,
                    new={"batch": b.batch_ref, "created": len(created), "skipped": len(skipped)}, request=request)
    return {"created": created, "skipped": skipped, "remaining": remaining}


def submit(db: Session, b: SimulationBatch, data: BatchItemsAction, user: User, scope: Optional[list[int]],
           request: Optional[Request] = None) -> dict[str, Any]:
    """Submit the batch's DRAFT proposals to the checker. Each goes through the normal workflow rules
    (only its maker may submit, no blocking violations, explanation present); checkers and approvers still
    act on each proposal separately."""
    if "workflow:submit" not in user.permission_codes:
        raise Forbidden("Missing permission workflow:submit")
    q = (select(Simulation).join(SimulationBatchItem, SimulationBatchItem.simulation_id == Simulation.id)
         .where(SimulationBatchItem.batch_id == b.id, Simulation.is_deleted.is_(False), Simulation.status == "DRAFT"))
    if scope is not None:
        q = q.where(SimulationBatchItem.branch_id.in_(scope))
    if data.item_ids:
        q = q.where(SimulationBatchItem.id.in_(data.item_ids))
    sims = db.scalars(q.order_by(Simulation.id).limit(settings.BATCH_ACTION_LIMIT)).unique().all()
    submitted, skipped = [], []
    for sim in sims:
        try:
            with db.begin_nested():
                apply_action(db, sim, user, WorkflowAction(action="SUBMIT", remarks=f"Submitted with bulk simulation {b.batch_ref}"),
                             request)
            submitted.append(sim.simulation_ref)
        except Exception as exc:
            skipped.append({"simulation_ref": sim.simulation_ref, "reason": getattr(exc, "message", str(exc))})
    # a proposal refused here stays a draft: count only those not yet tried in this call as remaining
    remaining = 0
    if data.all_eligible and len(sims) == settings.BATCH_ACTION_LIMIT:
        remaining = (db.scalar(select(func.count()).select_from(q.order_by(None).subquery())) or 0) - len(skipped)
    return {"submitted": submitted, "skipped": skipped, "remaining": max(0, remaining)}


# ------------------------------------------------------------------ export

EXPORT_COLUMNS = [
    ("Loan_No", "loan_account_number"), ("Customer_Name", "customer_name"), ("Hub_Branch", "branch"),
    ("State", "state"), ("Product", "product"), ("Loan_Dpd", "current_dpd"), ("Loan_Balance (POS)", "principal_outstanding"),
    ("Total_Overdue", "overdue_total"), ("Scheme", "scheme_name"), ("Version", "scheme_version_no"),
    ("Outcome", "outcome"), ("Existing_EMI", "existing_emi"), ("Proposed_EMI", "proposed_emi"),
    ("EMI_After_Period", "emi_after_period"), ("Existing_Tenure", "existing_tenure"),
    ("Proposed_Tenure", "proposed_tenure"), ("Additional_Interest", "additional_interest"),
    ("Overdue_Capitalised", "overdue_capitalised"), ("Processing_Fee", "processing_fee"),
    ("Proposed_Maturity", "proposed_maturity_date"), ("Reasons", "reasons"), ("Proposal_Ref", "simulation_ref"),
    ("Proposal_Status", "simulation_status"), ("Not_Saved_Because", "promote_note"),
]
MONEY_KEYS = {"principal_outstanding", "overdue_total", "existing_emi", "proposed_emi", "emi_after_period",
              "additional_interest", "overdue_capitalised", "processing_fee"}


def export_xlsx(db: Session, b: SimulationBatch, scope: Optional[list[int]]) -> bytes:
    wb = Workbook()
    head_font, head_fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F4E79")
    ws = wb.active
    ws.title = "Summary"
    s = summary(db, b, scope)
    info = batch_out(db, b)
    rows = [["Bulk simulation", b.batch_ref], ["Name", b.name or ""], ["Run by", info["created_by"]],
            ["Run on", info["finished_at"] or info["created_at"]], ["Scheme mode", b.scheme_mode],
            ["Schemes", ", ".join(f"{v['scheme_name']} v{v['version_no']}" for v in info["schemes"])],
            ["Parameters", ", ".join(f"{k}={v}" for k, v in b.params.items())],
            ["Criteria", ", ".join(f"{k}={v}" for k, v in b.criteria.items()) or "All loans"], [],
            ["Loans", s["loans"]], ["Eligible", s["eligible_loans"]], ["Ineligible", s["ineligible_loans"]],
            ["Errors", s["error_loans"]], ["Saved as proposals", s["saved"]], ["Total POS", float(s["total_pos"])],
            ["Eligible POS", float(s["eligible_pos"])], [], ["Top reasons", "Count", "Type", "Example"]]
    rows += [[f"{r['code']}: {r['title']}", r["count"],
              "Calculation error" if r["outcome"] == "ERROR" else "Scheme rule not met", r["example"]]
             for r in s["top_reasons"]]
    for r in rows:
        ws.append(r)
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 60, 60

    ws2 = wb.create_sheet("Loans")
    ws2.append([h for h, _ in EXPORT_COLUMNS])
    for c in ws2[1]:
        c.font, c.fill = head_font, head_fill
    items = db.scalars(items_query(b, scope)).unique().all()
    sims = sims_for(db, items)
    for i in items:
        d = item_out(i, sims)
        row = []
        for _, k in EXPORT_COLUMNS:
            v = d.get(k)
            if k == "reasons":
                v = "; ".join(r["message"] for r in v or [] if r.get("severity", "ERROR") == "ERROR")
            elif k in MONEY_KEYS and v is not None:
                v = float(v)
            row.append(v)
        ws2.append(row)
    for col, width in zip("ABCDEFGHIJKLMNOPQRSTUVWX", (14, 24, 16, 16, 9, 9, 16, 14, 30, 8, 12, 13, 13, 14, 10,
                                                      10, 16, 16, 13, 14, 60, 22, 14, 40)):
        ws2.column_dimensions[col].width = width
    ws2.freeze_panes = "B2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
