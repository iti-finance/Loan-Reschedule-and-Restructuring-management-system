"""Loan persistence and conversion to engine inputs."""
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError, Conflict, NotFound
from app.engine.policy import OVERDUE_COMPONENTS
from app.engine.scenarios import LoanState
from app.engine.types import Frequency
from app.models import Borrower, Branch, LoanAccount, LoanOverdueComponent, LoanSchedule, Product, Simulation, User
from app.schemas import LoanIn, LoanOut, ScheduleIn, loan_flags
from app.services.audit import snapshot

LOAN_AUDIT_FIELDS = ["loan_account_number", "principal_outstanding", "interest_rate", "emi_amount", "emis_pending",
                     "next_due_date", "maturity_date", "current_dpd", "data_as_of_date"]


def get_loan(db: Session, loan_id: int, branch_ids: Optional[list[int]] = None) -> LoanAccount:
    loan = db.get(LoanAccount, loan_id)
    if not loan or loan.is_deleted:
        raise NotFound("Loan account")
    if branch_ids is not None and loan.branch_id not in branch_ids:
        raise NotFound("Loan account")
    return loan


def _lookup(db: Session, data: LoanIn) -> tuple[Branch, Product]:
    branch = db.scalar(select(Branch).where(Branch.code == data.branch_code, Branch.is_deleted.is_(False)))
    if not branch:
        raise AppError(f"Unknown branch code {data.branch_code}", "INVALID_BRANCH", 422)
    product = db.scalar(select(Product).where(Product.code == data.product_code, Product.is_deleted.is_(False)))
    if not product:
        raise AppError(f"Unknown product code {data.product_code}", "INVALID_PRODUCT", 422)
    return branch, product


def upsert_loan(db: Session, data: LoanIn, user: User, source: str = "MANUAL",
                upload_id: Optional[int] = None, existing: Optional[LoanAccount] = None) -> tuple[LoanAccount, dict, dict]:
    """Create or update a loan. Returns (loan, old_snapshot, new_snapshot) for auditing."""
    branch, product = _lookup(db, data)
    if existing is None:
        dup = db.scalar(select(LoanAccount).where(LoanAccount.loan_account_number == data.loan_account_number))
        if dup and not dup.is_deleted:
            raise Conflict(f"Loan account {data.loan_account_number} already exists")
        existing = dup  # a deleted loan number is restored with the new data
    # An inactive branch keeps the loans it has, but gets no new ones (nor loans moved to it).
    if not branch.is_active and (existing is None or existing.is_deleted or existing.branch_id != branch.id):
        raise AppError(f"Branch {branch.code} is inactive: no new loans can be booked at it", "BRANCH_INACTIVE", 422)
    if existing is not None and existing.is_deleted:
        existing.is_deleted = False
        existing.schedule_rows.clear()  # the old actual schedule belongs to the deleted record
        db.flush()
    borrower = db.scalar(select(Borrower).where(Borrower.customer_id == data.customer_id))
    if borrower is None:
        borrower = Borrower(customer_id=data.customer_id, name=data.customer_name, mobile=data.mobile_number)
        db.add(borrower)
        db.flush()
    else:
        borrower.name, borrower.mobile = data.customer_name, data.mobile_number

    loan = existing or LoanAccount(loan_account_number=data.loan_account_number, created_by=user.id)
    old = snapshot(loan, LOAN_AUDIT_FIELDS) if existing else {}
    if existing and existing.loan_account_number != data.loan_account_number:
        raise AppError("Loan account number cannot be changed", "IMMUTABLE_FIELD", 422)
    loan.borrower_id = borrower.id
    loan.branch_id, loan.product_id = branch.id, product.id
    for f in ("vehicle_registration_number", "dealer_name", "disbursement_date", "original_loan_amount",
              "original_tenure", "interest_rate", "interest_rate_type", "emi_frequency", "first_emi_date",
              "last_emi_due_date", "next_due_date", "maturity_date", "principal_outstanding", "current_dpd",
              "emis_paid", "emis_pending", "last_payment_date", "data_as_of_date",
              "spoke_branch", "vehicle_condition", "manufacturer", "loan_status", "closure_date", "due_day",
              "emis_due", "emis_balance", "npa_flag", "npa_sub_class"):
        setattr(loan, f, getattr(data, f))
    if "nach_flag" in data.model_fields_set:
        loan.nach_flag = data.nach_flag
    loan.emi_amount = data.emi_amount
    loan.source = source
    loan.upload_id = upload_id
    if existing is None:
        db.add(loan)
        db.flush()

    comps = data.overdue.as_components()
    current = {c.component_code: c for c in loan.overdue_components}
    for code in OVERDUE_COMPONENTS:
        if code in current:
            current[code].amount = comps[code]
        else:
            loan.overdue_components.append(LoanOverdueComponent(component_code=code, amount=comps[code]))
    db.flush()
    new = snapshot(loan, LOAN_AUDIT_FIELDS)
    new["overdue"] = {k: str(v) for k, v in comps.items()}
    return loan, old, new


# A proposal in one of these states is still being worked on: its loan cannot be deleted.
IN_PROGRESS_STATUSES = ("SUBMITTED", "UNDER_REVIEW", "APPROVED", "COMMUNICATED")

# ---------------------------------------------------------------- restructure status (derived, never stored)
# A loan is RESTRUCTURED once any restructuring proposal on it is implemented, otherwise RESCHEDULED once any
# rescheduling proposal is implemented (restructuring takes precedence: it is the regulatory classification).
# PENDING: not yet rescheduled or restructured, and no proposal in progress (drafts don't count as in progress).
RESTRUCTURE_FILTERS = ("PENDING", "IN_PROGRESS", "RESCHEDULED", "RESTRUCTURED")


def ensure_no_relief_given(db: Session, loan: LoanAccount) -> None:
    """Relief is given only once per loan: once a rescheduling or restructuring proposal on it has been
    implemented in the LMS, no further simulation or proposal is allowed."""
    done = db.scalars(select(Simulation).where(Simulation.loan_account_id == loan.id, Simulation.is_deleted.is_(False),
                                               Simulation.status == "IMPLEMENTED").order_by(Simulation.id.desc()).limit(1)).first()
    if done:
        kind = "restructured" if done.scheme_type == "RESTRUCTURING" else "rescheduled"
        on = implemented_on(done)
        raise AppError(f"This loan was already {kind}{f' on {on:%d %b %Y}' if on else ''} under proposal "
                       f"{done.simulation_ref}. Relief is allowed only once per loan.", "RELIEF_ALREADY_GIVEN", 409)


def _sims_of_loan(*conds):
    return (select(Simulation.id).where(Simulation.loan_account_id == LoanAccount.id,
                                        Simulation.is_deleted.is_(False), *conds).exists())


def restructure_filter(q, status: Optional[str]):
    """Narrow a LoanAccount query to one restructure status (see RESTRUCTURE_FILTERS)."""
    if not status:
        return q
    implemented = lambda t: _sims_of_loan(Simulation.status == "IMPLEMENTED", Simulation.scheme_type == t)
    if status == "PENDING":
        return q.where(~_sims_of_loan(Simulation.status.in_(IN_PROGRESS_STATUSES + ("IMPLEMENTED",))))
    if status == "IN_PROGRESS":
        return q.where(_sims_of_loan(Simulation.status.in_(IN_PROGRESS_STATUSES)))
    if status == "RESTRUCTURED":
        return q.where(implemented("RESTRUCTURING"))
    if status == "RESCHEDULED":
        return q.where(implemented("RESCHEDULING"), ~implemented("RESTRUCTURING"))
    raise AppError(f"Restructure status must be one of {', '.join(RESTRUCTURE_FILTERS)}", "INVALID_FILTER", 422)


def implemented_on(sim: Simulation) -> Optional[date]:
    """The day the IMPLEMENT action was recorded (from the approval history)."""
    acts = [h.acted_at for h in (sim.workflow.history if sim.workflow else []) if h.action == "IMPLEMENT"]
    return max(acts).date() if acts else None


def restructure_info(db: Session, loan_ids: list[int]) -> dict[int, dict]:
    """Restructure status fields for LoanOut, for a page of loans in one query."""
    out: dict[int, dict] = {}
    if not loan_ids:
        return out
    sims = db.scalars(select(Simulation).where(
        Simulation.loan_account_id.in_(loan_ids), Simulation.is_deleted.is_(False),
        Simulation.status.in_(IN_PROGRESS_STATUSES + ("IMPLEMENTED",))).order_by(Simulation.id)).unique().all()
    for s in sims:
        d = out.setdefault(s.loan_account_id, {})
        if s.status in IN_PROGRESS_STATUSES:
            d["in_progress_ref"] = s.simulation_ref
            continue
        kind = "RESTRUCTURED" if s.scheme_type == "RESTRUCTURING" else "RESCHEDULED"
        if kind == "RESTRUCTURED" or d.get("restructure_status") != "RESTRUCTURED":
            d["restructure_status"] = kind
        d["restructured_on"], d["restructure_ref"] = implemented_on(s), s.simulation_ref
    return out


def with_restructure(db: Session, loans: list[LoanAccount]) -> list[LoanOut]:
    info = restructure_info(db, [x.id for x in loans])
    return [LoanOut.model_validate(x).model_copy(update=info.get(x.id, {})) for x in loans]


def borrower_loan_counts(db: Session, borrower_ids: list[int], branch_ids: Optional[list[int]] = None) -> dict[int, int]:
    """Active (not deleted) loan accounts per borrower, i.e. per Customer_Id, in one query.
    With branch_ids, only those branches' loans count, so branch users see only what they can open."""
    if not borrower_ids:
        return {}
    q = (select(LoanAccount.borrower_id, func.count(LoanAccount.id))
         .where(LoanAccount.borrower_id.in_(set(borrower_ids)), LoanAccount.is_deleted.is_(False))
         .group_by(LoanAccount.borrower_id))
    if branch_ids is not None:
        q = q.where(LoanAccount.branch_id.in_(branch_ids))
    return dict(db.execute(q).all())


def with_customer_loans(db: Session, loans: list[LoanAccount], branch_ids: Optional[list[int]] = None) -> list[LoanOut]:
    """LoanOut for the Loan Accounts list: restructure status plus how many loans the same customer has."""
    counts = borrower_loan_counts(db, [x.borrower_id for x in loans], branch_ids)
    return [o.model_copy(update={"customer_loan_count": counts.get(x.borrower_id, 1)})
            for x, o in zip(loans, with_restructure(db, loans))]


def delete_loan(db: Session, loan: LoanAccount) -> dict:
    """Soft-delete a loan. Its draft simulations go with it; rejected / implemented proposals stay as history.
    Returns a snapshot for the audit log."""
    sims = db.scalars(select(Simulation).where(Simulation.loan_account_id == loan.id,
                                               Simulation.is_deleted.is_(False))).unique().all()
    busy = sorted(s.simulation_ref for s in sims if s.status in IN_PROGRESS_STATUSES)
    if busy:
        raise AppError(f"Loan {loan.loan_account_number} has proposals in progress ({', '.join(busy)}); "
                       "finish or reject them before deleting the loan", "LOAN_IN_USE", 409, {"simulations": busy})
    drafts = [s for s in sims if s.status == "DRAFT"]
    for s in drafts:
        s.is_deleted = True
    loan.is_deleted = True
    db.flush()
    old = snapshot(loan, LOAN_AUDIT_FIELDS)
    old["draft_simulations_deleted"] = [s.simulation_ref for s in drafts]
    return old


def replace_schedule(db: Session, loan: LoanAccount, data: ScheduleIn) -> int:
    nos = [r.instalment_no for r in data.rows]
    if len(nos) != len(set(nos)):
        raise AppError("Duplicate instalment numbers in schedule", "DUPLICATE_INSTALMENT", 422)
    loan.schedule_rows.clear()
    db.flush()
    for r in data.rows:
        loan.schedule_rows.append(LoanSchedule(**r.model_dump()))
    db.flush()
    return len(data.rows)


def to_loan_state(loan: LoanAccount) -> LoanState:
    flags = loan_flags(loan.emis_pending, loan.original_tenure, loan.emis_due, loan.principal_outstanding)
    if flags:   # saved with a flag: not eligible for rescheduling or restructuring
        raise AppError("; ".join(flags), "LOAN_NOT_ELIGIBLE", 422)
    pending = [r for r in loan.schedule_rows if r.status == "FUTURE"]  # overdue (DUE) rows are held as overdue components
    actual = [{
        "instalment_no": r.instalment_no, "due_date": r.due_date, "emi": r.emi,
        "principal_component": r.principal_component, "interest_component": r.interest_component,
        "opening_principal": r.opening_principal, "closing_principal": r.closing_principal,
    } for r in pending] or None
    return LoanState(
        loan_account_number=loan.loan_account_number,
        principal_outstanding=Decimal(loan.principal_outstanding),
        interest_rate=Decimal(loan.interest_rate),
        emi=Decimal(loan.emi_amount),
        next_due_date=loan.next_due_date,
        remaining_instalments=loan.emis_pending,
        frequency=Frequency(loan.emi_frequency),
        current_dpd=loan.current_dpd,
        product_code=loan.product.code,
        state=loan.branch.state,
        branch_code=loan.branch.code,
        overdues={c.component_code: Decimal(c.amount) for c in loan.overdue_components},
        actual_schedule=actual,
        as_of_date=loan.data_as_of_date,
    )


def loan_snapshot(loan: LoanAccount) -> dict:
    """Frozen copy of loan inputs stored on each simulation for reproducibility."""
    st = to_loan_state(loan)
    return {
        "loan_account_number": st.loan_account_number,
        "customer_id": loan.borrower.customer_id,
        "customer_name": loan.borrower.name,
        "branch_code": loan.branch.code,
        "branch_name": loan.branch.name,
        "spoke_branch": loan.spoke_branch,
        "state": loan.branch.state,
        "product_code": loan.product.code,
        "product_name": loan.product.name,
        "vehicle_registration_number": loan.vehicle_registration_number,
        "principal_outstanding": str(st.principal_outstanding),
        "interest_rate": str(st.interest_rate),
        "emi": str(st.emi),
        "next_due_date": st.next_due_date.isoformat(),
        "remaining_instalments": st.remaining_instalments,
        "frequency": st.frequency.value,
        "current_dpd": st.current_dpd,
        "overdues": {k: str(v) for k, v in st.overdues.items()},
        "actual_schedule": [{k: (v.isoformat() if hasattr(v, "isoformat") else (str(v) if v is not None else None))
                             for k, v in r.items()} for r in (st.actual_schedule or [])] or None,
        "as_of_date": st.as_of_date.isoformat() if st.as_of_date else None,
    }


def state_from_snapshot(s: dict) -> LoanState:
    from datetime import date
    return LoanState(
        loan_account_number=s["loan_account_number"],
        principal_outstanding=Decimal(s["principal_outstanding"]),
        interest_rate=Decimal(s["interest_rate"]),
        emi=Decimal(s["emi"]),
        next_due_date=date.fromisoformat(s["next_due_date"]),
        remaining_instalments=int(s["remaining_instalments"]),
        frequency=Frequency(s["frequency"]),
        current_dpd=int(s["current_dpd"]),
        product_code=s.get("product_code"),
        state=s.get("state"),
        branch_code=s.get("branch_code"),
        overdues={k: Decimal(v) for k, v in s.get("overdues", {}).items()},
        actual_schedule=s.get("actual_schedule"),
        as_of_date=date.fromisoformat(s["as_of_date"]) if s.get("as_of_date") else None,
    )
