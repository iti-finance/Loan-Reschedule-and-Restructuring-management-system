"""Existing / Rescheduled / Restructured scenario builders.

Key difference (spec §3):
  * RESCHEDULING keeps the principal outstanding unchanged. Overdues are NOT added
    to principal; they remain payable separately. Only EMI/tenure/maturity change.
  * RESTRUCTURING capitalises *policy-eligible* overdue components into principal
    (Revised Principal = Principal Outstanding + Eligible Overdues) and builds a new
    schedule on the revised principal. Non-eligible components remain payable.

Total future repayment (cash the borrower must still pay) is computed on the same
basis for every scenario so the comparison is fair:
    scheduled future instalments + overdues payable outside the schedule + fees
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Optional

from .core import (
    calculate_tenure,
    generate_moratorium_schedule,
    generate_reduced_emi_schedule,
    generate_schedule,
    instalments_until,
    schedule_from_actual,
)
from .decimal_utils import HUNDRED, ZERO, D, format_inr, money
from .policy import COMPONENT_LABELS, MORATORIUM_INTEREST_LABELS, OVERDUE_COMPONENTS, SchemePolicy
from .types import EngineError, Frequency, Schedule

# REDUCED_EMI_PERIOD: reduced EMI for the first N instalments, then the existing EMI until repaid. Optionally a
# moratorium of M months comes first (moratorium_months): no EMI for M, reduced EMI for N, then the existing EMI.
# MORATORIUM: no EMI for N months (interest treated per scheme policy), then the remaining EMIs plus any
# additional months.
TENURE_MODES = ("PROPOSED_EMI", "ADDITIONAL_TENURE", "MATURITY_DATE", "KEEP_TENURE", "REDUCED_EMI_PERIOD", "MORATORIUM")
STEPPED_MODES = ("REDUCED_EMI_PERIOD", "MORATORIUM")   # a different EMI for the first N instalments
# MORATORIUM: how the EMI after the moratorium is set.
#   RECALCULATED: computed to repay the capitalised outstanding over the remaining EMIs (+ additional months).
#   CONTRACTUAL:  the loan's current (contractual) EMI continues; the tenure extends until repaid.
#   CUSTOM:       an EMI entered by the user (proposed_emi); the tenure extends until repaid.
MORATORIUM_EMI_BASES = ("RECALCULATED", "CONTRACTUAL", "CUSTOM")
MORATORIUM_EMI_BASIS_LABELS = {"RECALCULATED": "recalculated", "CONTRACTUAL": "the contractual EMI",
                               "CUSTOM": "the EMI entered"}


@dataclass
class LoanState:
    loan_account_number: str
    principal_outstanding: Decimal
    interest_rate: Decimal
    emi: Decimal
    next_due_date: date
    remaining_instalments: int
    frequency: Frequency = Frequency.MONTHLY
    current_dpd: int = 0
    product_code: Optional[str] = None
    state: Optional[str] = None
    branch_code: Optional[str] = None   # hub branch, for schemes limited to some branches
    overdues: dict[str, Decimal] = field(default_factory=dict)
    actual_schedule: Optional[list[dict]] = None   # pending instalments from LMS, if available
    as_of_date: Optional[date] = None

    def __post_init__(self) -> None:
        self.principal_outstanding = D(self.principal_outstanding, "principal_outstanding")
        self.interest_rate = D(self.interest_rate, "interest_rate")
        self.emi = D(self.emi, "emi")
        if self.principal_outstanding <= 0:
            raise EngineError("Principal outstanding must be greater than zero", code="INVALID_PRINCIPAL", field="principal_outstanding")
        if self.emi <= 0:
            raise EngineError("Existing EMI must be greater than zero", code="INVALID_EMI", field="emi")
        if int(self.remaining_instalments) <= 0:
            raise EngineError("Number of pending EMIs must be greater than zero", code="INVALID_TENURE", field="remaining_instalments")
        self.remaining_instalments = int(self.remaining_instalments)
        clean: dict[str, Decimal] = {}
        for k, v in (self.overdues or {}).items():
            if k not in OVERDUE_COMPONENTS:
                raise EngineError(f"Unknown overdue component {k}", code="INVALID_COMPONENT", field=k)
            amt = D(v if v not in (None, "") else 0, k)
            if amt < 0:
                raise EngineError(f"{COMPONENT_LABELS[k]} cannot be negative", code="NEGATIVE_AMOUNT", field=k)
            clean[k] = money(amt)
        self.overdues = clean

    @property
    def total_overdue(self) -> Decimal:
        return money(sum(self.overdues.values(), ZERO))


@dataclass
class ProposalInput:
    tenure_mode: str = "ADDITIONAL_TENURE"
    proposed_emi: Optional[Decimal] = None
    additional_tenure: Optional[int] = None
    proposed_maturity_date: Optional[date] = None
    next_due_date: Optional[date] = None   # first due date of the revised schedule (defaults to loan's next due)
    reduced_emi: Optional[Decimal] = None          # REDUCED_EMI_PERIOD only
    reduced_emi_months: Optional[int] = None       # REDUCED_EMI_PERIOD only: number of reduced instalments
    # MORATORIUM: months without EMI (additional_tenure = months added after).
    # REDUCED_EMI_PERIOD: optional months without EMI before the reduced EMI period (None = no moratorium).
    moratorium_months: Optional[int] = None
    moratorium_emi_basis: str = "RECALCULATED"     # MORATORIUM only: see MORATORIUM_EMI_BASES (CUSTOM uses proposed_emi)
    # REDUCED_EMI_PERIOD only: how the EMI after the reduced period is set (same choices as MORATORIUM_EMI_BASES).
    # CONTRACTUAL (default, and what proposals saved before this option had): the current EMI, tenure extends.
    # RECALCULATED: equal EMIs that repay by the current maturity (+ moratorium months + additional_tenure).
    # CUSTOM: proposed_emi, tenure extends.
    emi_after_basis: str = "CONTRACTUAL"
    # Date the scheme's validity window is checked against: the day the simulation is run
    # (or was first saved, when it is re-run). Not the loan's data-as-of date. None = today.
    evaluation_date: Optional[date] = None

    def __post_init__(self) -> None:
        if self.tenure_mode not in TENURE_MODES:
            raise EngineError(f"tenure_mode must be one of {TENURE_MODES}", code="INVALID_MODE", field="tenure_mode")
        if self.tenure_mode == "REDUCED_EMI_PERIOD":
            if self.reduced_emi in (None, ""):
                raise EngineError("Reduced EMI is required", code="MISSING_VALUE", field="reduced_emi")
            if self.reduced_emi_months in (None, ""):
                raise EngineError("Reduced EMI period (months) is required", code="MISSING_VALUE", field="reduced_emi_months")
            self.reduced_emi = money(D(self.reduced_emi, "reduced_emi"))
            self.reduced_emi_months = int(self.reduced_emi_months)
            if self.reduced_emi_months <= 0:
                raise EngineError("Reduced EMI period must be at least 1 month", code="INVALID_PERIOD", field="reduced_emi_months")
            if self.moratorium_months in (None, "", 0):
                self.moratorium_months = None
            else:
                self.moratorium_months = int(self.moratorium_months)
                if self.moratorium_months <= 0:
                    raise EngineError("Moratorium period must be at least 1 month", code="INVALID_PERIOD",
                                      field="moratorium_months")
            self.emi_after_basis = self.emi_after_basis or "CONTRACTUAL"
            if self.emi_after_basis not in MORATORIUM_EMI_BASES:
                raise EngineError(f"EMI after the reduced period must be one of {MORATORIUM_EMI_BASES}",
                                  code="INVALID_MODE", field="emi_after_basis")
            if self.emi_after_basis == "CUSTOM":
                if self.proposed_emi in (None, ""):
                    raise EngineError("EMI after the reduced period is required", code="MISSING_VALUE", field="proposed_emi")
                self.proposed_emi = money(D(self.proposed_emi, "proposed_emi"))
            # with a fixed EMI the tenure follows from the EMI, so additional months do not apply
            self.additional_tenure = int(self.additional_tenure or 0) if self.emi_after_basis == "RECALCULATED" else 0
        if self.tenure_mode == "MORATORIUM":
            if self.moratorium_months in (None, ""):
                raise EngineError("Moratorium period (months) is required", code="MISSING_VALUE", field="moratorium_months")
            self.moratorium_months = int(self.moratorium_months)
            if self.moratorium_months <= 0:
                raise EngineError("Moratorium period must be at least 1 month", code="INVALID_PERIOD", field="moratorium_months")
            self.moratorium_emi_basis = self.moratorium_emi_basis or "RECALCULATED"
            if self.moratorium_emi_basis not in MORATORIUM_EMI_BASES:
                raise EngineError(f"EMI after the moratorium must be one of {MORATORIUM_EMI_BASES}",
                                  code="INVALID_MODE", field="moratorium_emi_basis")
            if self.moratorium_emi_basis == "CUSTOM":
                if self.proposed_emi in (None, ""):
                    raise EngineError("EMI after the moratorium is required", code="MISSING_VALUE", field="proposed_emi")
                self.proposed_emi = money(D(self.proposed_emi, "proposed_emi"))
            # with a fixed EMI the tenure follows from the EMI, so additional months do not apply
            self.additional_tenure = int(self.additional_tenure or 0) if self.moratorium_emi_basis == "RECALCULATED" else 0
        if self.tenure_mode == "PROPOSED_EMI" and self.proposed_emi in (None, ""):
            raise EngineError("Proposed EMI is required", code="MISSING_VALUE", field="proposed_emi")
        if self.tenure_mode == "ADDITIONAL_TENURE" and self.additional_tenure in (None, ""):
            raise EngineError("Additional tenure is required", code="MISSING_VALUE", field="additional_tenure")
        if self.tenure_mode == "MATURITY_DATE" and not self.proposed_maturity_date:
            raise EngineError("Proposed maturity date is required", code="MISSING_VALUE", field="proposed_maturity_date")


@dataclass
class Violation:
    code: str
    message: str
    severity: str = "ERROR"   # ERROR blocks submission; WARNING is informational

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "severity": self.severity}


@dataclass
class ScenarioResult:
    scenario_type: str                      # EXISTING | RESCHEDULING | RESTRUCTURING
    principal_outstanding: Decimal          # principal at start of this scenario's schedule
    interest_rate: Decimal
    emi: Decimal
    remaining_tenure: int
    total_future_interest: Decimal
    total_scheduled_payments: Decimal
    overdue_total: Decimal
    overdue_capitalised: Decimal
    overdue_payable_separately: Decimal
    processing_fee: Decimal
    total_future_repayment: Decimal
    maturity_date: Optional[date]
    schedule: Schedule
    component_breakdown: list[dict] = field(default_factory=list)
    violations: list[Violation] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    inputs: dict[str, Any] = field(default_factory=dict)
    # Stepped EMI (REDUCED_EMI_PERIOD): ``emi`` is the reduced EMI, paid for ``reduced_emi_months``
    # instalments; ``emi_after_period`` applies from the next instalment.
    reduced_emi_months: int = 0
    emi_after_period: Optional[Decimal] = None
    # Moratorium: ``emi`` is 0 for ``reduced_emi_months`` (= moratorium_months) instalments; interest accrued in
    # that period is treated per ``moratorium_interest`` (CAPITALISE: ``moratorium_interest_amount`` is added
    # to the outstanding).
    moratorium_months: int = 0
    moratorium_interest: Optional[str] = None
    moratorium_interest_amount: Decimal = ZERO
    # REDUCED_EMI_PERIOD with a moratorium first: ``pre_moratorium_months`` instalments with no EMI come before
    # the reduced period, which is then instalments pre+1 .. pre+``reduced_emi_months``. ``moratorium_months``
    # stays 0 (it means the MORATORIUM mode); ``moratorium_interest*`` describe the interest accrued in it.
    pre_moratorium_months: int = 0

    @property
    def has_blocking_violations(self) -> bool:
        return any(v.severity == "ERROR" for v in self.violations)

    def to_dict(self, include_schedule: bool = True) -> dict[str, Any]:
        # Amounts always leave the engine in paise ("0.00", not "0"): a field set to ZERO is not otherwise rounded.
        m = lambda v: str(money(v))  # noqa: E731
        d = {
            "scenario_type": self.scenario_type,
            "principal_outstanding": m(self.principal_outstanding),
            "interest_rate": str(self.interest_rate),
            "emi": m(self.emi),
            "remaining_tenure": self.remaining_tenure,
            "total_future_interest": m(self.total_future_interest),
            "total_scheduled_payments": m(self.total_scheduled_payments),
            "overdue_total": m(self.overdue_total),
            "overdue_capitalised": m(self.overdue_capitalised),
            "overdue_payable_separately": m(self.overdue_payable_separately),
            "processing_fee": m(self.processing_fee),
            "total_future_repayment": m(self.total_future_repayment),
            "maturity_date": self.maturity_date.isoformat() if self.maturity_date else None,
            "component_breakdown": self.component_breakdown,
            "violations": [v.to_dict() for v in self.violations],
            "notes": self.notes + (self.schedule.notes if self.schedule else []),
            "schedule_basis": self.schedule.basis if self.schedule else None,
            "inputs": self.inputs,
            "reduced_emi_months": self.reduced_emi_months,
            "emi_after_period": m(self.emi_after_period) if self.emi_after_period is not None else None,
            "moratorium_months": self.moratorium_months,
            "moratorium_interest": self.moratorium_interest,
            "moratorium_interest_amount": m(self.moratorium_interest_amount),
            "pre_moratorium_months": self.pre_moratorium_months,
        }
        if include_schedule:
            d["schedule"] = [r.to_dict() for r in self.schedule.rows]
        return d


# ---------------------------------------------------------------- existing

def build_existing(loan: LoanState) -> ScenarioResult:
    notes: list[str] = []
    if loan.actual_schedule:
        schedule = schedule_from_actual(loan.actual_schedule)
        notes.append("Existing future schedule taken from the actual repayment schedule provided.")
        if abs(schedule.rows[0].opening_principal - money(loan.principal_outstanding)) > Decimal("1"):
            notes.append(
                f"Actual schedule opening principal ({format_inr(schedule.rows[0].opening_principal, True)}) differs from "
                f"principal outstanding entered ({format_inr(loan.principal_outstanding, True)}).")
    else:
        schedule = generate_schedule(
            loan.principal_outstanding, loan.interest_rate, loan.remaining_instalments,
            loan.next_due_date, loan.frequency, emi=loan.emi)
        notes.append("No actual schedule was provided: existing future schedule is projected from principal "
                     "outstanding, interest rate, current EMI and pending EMIs. Upload the LMS schedule for exact figures.")
        last = schedule.rows[-1].emi
        if abs(last - money(loan.emi)) > money(loan.emi) * Decimal("0.10"):
            notes.append(f"Projected last instalment ({format_inr(last)}) differs materially from the EMI ({format_inr(loan.emi)}); "
                         "the entered principal, rate, EMI and pending EMIs may be inconsistent.")
    s = schedule.summary
    assert s is not None
    total_overdue = loan.total_overdue
    return ScenarioResult(
        scenario_type="EXISTING",
        principal_outstanding=money(loan.principal_outstanding),
        interest_rate=loan.interest_rate,
        emi=money(loan.emi),
        remaining_tenure=s.instalments,
        total_future_interest=s.total_interest,
        total_scheduled_payments=s.total_payment,
        overdue_total=total_overdue,
        overdue_capitalised=ZERO,
        overdue_payable_separately=total_overdue,
        processing_fee=ZERO,
        total_future_repayment=money(s.total_payment + total_overdue),
        maturity_date=s.maturity_date,
        schedule=schedule,
        component_breakdown=[
            {"component": c, "label": COMPONENT_LABELS[c], "amount": str(loan.overdues.get(c, ZERO)),
             "eligible": False, "capitalised": "0.00", "payable_separately": str(loan.overdues.get(c, ZERO))}
            for c in OVERDUE_COMPONENTS
        ],
        notes=notes,
    )


# ---------------------------------------------------------------- eligibility

def check_eligibility(loan: LoanState, policy: SchemePolicy, on_date: Optional[date] = None) -> list[Violation]:
    v: list[Violation] = []
    # Validity means "can be used for simulations between these dates", so it is checked against the
    # simulation date, never the loan's data-as-of date (an LMS extract is usually a few days old).
    on_date = on_date or date.today()
    if policy.valid_from and on_date < policy.valid_from:
        v.append(Violation("SCHEME_NOT_YET_VALID", f"Scheme is valid only from {_d(policy.valid_from)}."))
    if policy.valid_to and on_date > policy.valid_to:
        v.append(Violation("SCHEME_EXPIRED", f"Scheme validity ended on {_d(policy.valid_to)}."))
    if policy.dpd_min is not None and loan.current_dpd < policy.dpd_min:
        v.append(Violation("DPD_BELOW_MIN", f"Current DPD {loan.current_dpd} is below the scheme minimum of {policy.dpd_min}."))
    if policy.dpd_max is not None and loan.current_dpd > policy.dpd_max:
        v.append(Violation("DPD_ABOVE_MAX", f"Current DPD {loan.current_dpd} exceeds the scheme maximum of {policy.dpd_max}."))
    if policy.eligible_products and loan.product_code not in policy.eligible_products:
        v.append(Violation("PRODUCT_NOT_ELIGIBLE", f"Product {loan.product_code} is not eligible for this scheme."))
    if policy.eligible_states and (loan.state or "").strip().casefold() not in {
            s.strip().casefold() for s in policy.eligible_states}:
        v.append(Violation("STATE_NOT_ELIGIBLE", f"State {loan.state} is not eligible for this scheme."))
    if policy.eligible_branches and (loan.branch_code or "").strip().casefold() not in {
            b.strip().casefold() for b in policy.eligible_branches}:
        v.append(Violation("BRANCH_NOT_ELIGIBLE", f"Branch {loan.branch_code} is not eligible for this scheme."))
    if policy.min_pos is not None:
        pos = loan.principal_outstanding + loan.overdues.get("OVERDUE_PRINCIPAL", ZERO)
        if pos < policy.min_pos:
            v.append(Violation("POS_BELOW_MIN", f"POS (incl. overdue principal) {format_inr(pos)} is below the scheme "
                                                f"minimum of {format_inr(policy.min_pos)}."))
    if policy.min_emis_pending is not None and loan.remaining_instalments < policy.min_emis_pending:
        v.append(Violation("EMIS_PENDING_BELOW_MIN", f"{loan.remaining_instalments} EMIs pending is below the scheme "
                                                     f"minimum of {policy.min_emis_pending}."))
    return v


def _policy_checks(policy: SchemePolicy, existing_n: int, new_n: int, emi: Decimal) -> list[Violation]:
    v: list[Violation] = []
    additional = new_n - existing_n
    if policy.min_additional_tenure is not None and additional < policy.min_additional_tenure:
        v.append(Violation("TENURE_BELOW_MIN", f"Additional tenure {additional} is below the scheme minimum of {policy.min_additional_tenure}."))
    if policy.max_additional_tenure is not None and additional > policy.max_additional_tenure:
        v.append(Violation("TENURE_ABOVE_MAX", f"Additional tenure {additional} exceeds the scheme maximum of {policy.max_additional_tenure}."))
    if policy.max_total_remaining_tenure is not None and new_n > policy.max_total_remaining_tenure:
        v.append(Violation("TOTAL_TENURE_ABOVE_MAX", f"Revised remaining tenure {new_n} exceeds the scheme maximum of {policy.max_total_remaining_tenure}."))
    if policy.min_emi is not None and emi < policy.min_emi:
        v.append(Violation("EMI_BELOW_MIN", f"EMI {format_inr(emi)} is below the scheme minimum of {format_inr(policy.min_emi)}."))
    if policy.max_emi is not None and emi > policy.max_emi:
        v.append(Violation("EMI_ABOVE_MAX", f"EMI {format_inr(emi)} exceeds the scheme maximum of {format_inr(policy.max_emi)}."))
    return v


def _reduced_period_checks(policy: SchemePolicy, p: ProposalInput) -> list[Violation]:
    """Scheme rules for a temporary reduced EMI. The scheme's min/max EMI apply to the EMI after the period."""
    v: list[Violation] = []
    if p.tenure_mode != "REDUCED_EMI_PERIOD":
        return v
    if not policy.allow_reduced_emi:
        v.append(Violation("REDUCED_EMI_NOT_PERMITTED", "This scheme does not allow a reduced EMI period."))
    if policy.max_reduced_emi_months is not None and p.reduced_emi_months > policy.max_reduced_emi_months:  # type: ignore[operator]
        v.append(Violation("REDUCED_PERIOD_ABOVE_MAX",
                           f"Reduced EMI period of {p.reduced_emi_months} months exceeds the scheme maximum of "
                           f"{policy.max_reduced_emi_months} months."))
    if policy.min_reduced_emi is not None and p.reduced_emi < policy.min_reduced_emi:  # type: ignore[operator]
        v.append(Violation("REDUCED_EMI_BELOW_MIN",
                           f"Reduced EMI {format_inr(p.reduced_emi)} is below the scheme minimum of {format_inr(policy.min_reduced_emi)}."))
    return v


def _moratorium_checks(policy: SchemePolicy, p: ProposalInput) -> list[Violation]:
    """Scheme rules for a moratorium (on its own, or ahead of a reduced EMI period). The scheme's min/max EMI
    apply to the EMI after the moratorium."""
    v: list[Violation] = []
    if not (p.tenure_mode == "MORATORIUM" or (p.tenure_mode == "REDUCED_EMI_PERIOD" and p.moratorium_months)):
        return v
    if not policy.allow_moratorium:
        v.append(Violation("MORATORIUM_NOT_PERMITTED", "This scheme does not allow a moratorium."))
    if policy.max_moratorium_months is not None and p.moratorium_months > policy.max_moratorium_months:  # type: ignore[operator]
        v.append(Violation("MORATORIUM_ABOVE_MAX",
                           f"Moratorium of {p.moratorium_months} months exceeds the scheme maximum of "
                           f"{policy.max_moratorium_months} months."))
    return v


def _proposed_schedule(principal: Decimal, rate: Decimal, existing_n: int, first_due: date,
                       loan: LoanState, policy: SchemePolicy, p: ProposalInput) -> tuple[Schedule, Optional[Decimal]]:
    """Build the proposed schedule. Returns (schedule, emi_after_period); the latter only for a reduced EMI
    period or a moratorium (the EMI from the end of the period)."""
    if p.tenure_mode == "MORATORIUM":
        # the EMIs left today, plus any additional months, all start after the moratorium
        repay_n = existing_n + p.additional_tenure  # type: ignore[operator]
        if repay_n <= 0:
            raise EngineError("At least one EMI must remain after the moratorium", code="INVALID_TENURE",
                              field="additional_tenure")
        fixed = (money(loan.emi) if p.moratorium_emi_basis == "CONTRACTUAL"
                 else p.proposed_emi if p.moratorium_emi_basis == "CUSTOM" else None)
        return generate_moratorium_schedule(principal, rate, first_due, p.moratorium_months, repay_n,  # type: ignore[arg-type]
                                            loan.frequency, rounding=policy.rounding, day_count=policy.day_count,
                                            interest_treatment=policy.moratorium_interest,
                                            emi_after=fixed)
    if p.tenure_mode == "REDUCED_EMI_PERIOD":
        pre = p.moratorium_months or 0
        # CONTRACTUAL: back to the existing EMI; CUSTOM: the EMI entered (both: tenure extends as needed).
        # RECALCULATED: computed below. The reduced instalments count towards today's remaining EMIs, the
        # moratorium shifts them, so the repayment after the period has existing_n + additional - reduced EMIs.
        fixed = (money(loan.emi) if p.emi_after_basis == "CONTRACTUAL"
                 else p.proposed_emi if p.emi_after_basis == "CUSTOM" else None)
        repay_n = existing_n + p.additional_tenure - p.reduced_emi_months if fixed is None else None  # type: ignore[operator]
        schedule = generate_reduced_emi_schedule(principal, rate, first_due, p.reduced_emi, p.reduced_emi_months,  # type: ignore[arg-type]
                                                 fixed, loan.frequency, rounding=policy.rounding,
                                                 day_count=policy.day_count,
                                                 moratorium_instalments=pre,
                                                 interest_treatment=policy.moratorium_interest,
                                                 repayment_instalments=repay_n,
                                                 after_field="proposed_emi" if p.emi_after_basis == "CUSTOM" else "emi")
        end = pre + p.reduced_emi_months  # type: ignore[operator]
        after = fixed if fixed is not None else (schedule.rows[end].emi if len(schedule.rows) > end else None)
        return schedule, after
    n, emi = _resolve_tenure(principal, rate, existing_n, first_due, loan, policy, p)
    return generate_schedule(principal, rate, n, first_due, loan.frequency, emi=emi, rounding=policy.rounding,
                             day_count=policy.day_count), None


def _stepped_fields(schedule: Schedule, p: ProposalInput, after: Optional[Decimal], policy: SchemePolicy) -> dict[str, Any]:
    """ScenarioResult fields describing a reduced EMI period or a moratorium (empty for every other mode)."""
    if p.tenure_mode == "MORATORIUM":
        k = p.moratorium_months
        return {"reduced_emi_months": k, "emi_after_period": after, "moratorium_months": k,
                "moratorium_interest": policy.moratorium_interest,
                "moratorium_interest_amount": money(sum((r.interest_component for r in schedule.rows[:k]), ZERO))}  # type: ignore[index]
    if p.tenure_mode != "REDUCED_EMI_PERIOD":
        return {}
    # If the loan closes inside the period there is no "after" EMI to report.
    pre = p.moratorium_months or 0
    reduced_n = min(p.reduced_emi_months, len(schedule.rows) - pre)  # type: ignore[type-var]
    out: dict[str, Any] = {"reduced_emi_months": reduced_n,
                           "emi_after_period": after if len(schedule.rows) > pre + reduced_n else None}
    if pre:
        out.update(pre_moratorium_months=pre, moratorium_interest=policy.moratorium_interest,
                   moratorium_interest_amount=money(sum((r.interest_component for r in schedule.rows[:pre]), ZERO)))
    return out


def _stepped_notes(schedule: Schedule, p: ProposalInput, after: Optional[Decimal], policy: SchemePolicy) -> list[str]:
    """Notes describing a moratorium or a reduced EMI period."""
    return _period_notes(schedule, p, after, policy)


def _d(x) -> str:
    """Dates in notes read like the tables: 15 Feb 2027."""
    return x.strftime("%d %b %Y")


def _period_notes(schedule: Schedule, p: ProposalInput, after: Optional[Decimal], policy: SchemePolicy) -> list[str]:
    total = len(schedule.rows)
    if p.tenure_mode == "MORATORIUM":
        k = p.moratorium_months
        repay = total - k  # type: ignore[operator]
        # State both counts so they reconcile with "Remaining instalments" in the comparison (moratorium included).
        count = f"{repay} repayment instalments after the {k} moratorium instalments, {total} in all"
        accrued = money(sum((r.interest_component for r in schedule.rows[:k]), ZERO))  # type: ignore[index]
        if p.moratorium_emi_basis == "RECALCULATED":
            added = (f" (including {p.additional_tenure} additional month(s))" if p.additional_tenure > 0  # type: ignore[operator]
                     else f" (after reducing by {-p.additional_tenure} month(s))" if p.additional_tenure < 0 else "")  # type: ignore[operator]
            after_text = f"the EMI is {format_inr(after)} (recalculated) for {count}{added}."
        else:
            after_text = (f"the EMI is {format_inr(after)} ({MORATORIUM_EMI_BASIS_LABELS[p.moratorium_emi_basis]}), "
                          f"and the tenure extends until the loan is repaid: {count}.")
        return [f"Moratorium: no EMI for instalments 1–{k} (to {_d(schedule.rows[k - 1].due_date)}). "  # type: ignore[index, operator]
                f"Interest of {format_inr(accrued)} accrued in this period is {MORATORIUM_INTEREST_LABELS[policy.moratorium_interest]} "
                f"as per the scheme policy, so the outstanding becomes {format_inr(schedule.rows[k - 1].closing_principal)}. "  # type: ignore[index, operator]
                f"From instalment {k + 1} ({_d(schedule.rows[k].due_date)}) {after_text}"]  # type: ignore[index, operator]
    if p.tenure_mode != "REDUCED_EMI_PERIOD":
        return []
    pre = p.moratorium_months or 0
    notes: list[str] = []
    if pre:
        accrued = money(sum((r.interest_component for r in schedule.rows[:pre]), ZERO))
        notes.append(f"Moratorium: no EMI for instalments 1–{pre} (to {_d(schedule.rows[pre - 1].due_date)}). "
                     f"Interest of {format_inr(accrued)} accrued in this period is "
                     f"{MORATORIUM_INTEREST_LABELS[policy.moratorium_interest]} as per the scheme policy, so the "
                     f"outstanding becomes {format_inr(schedule.rows[pre - 1].closing_principal)}.")
    end = pre + p.reduced_emi_months  # type: ignore[operator]
    if total <= end:
        return notes
    first = pre + 1
    start = f"from instalment {end + 1} ({_d(schedule.rows[end].due_date)})"
    if p.emi_after_basis == "RECALCULATED":
        added = (f", including {p.additional_tenure} additional month(s)" if p.additional_tenure > 0  # type: ignore[operator]
                 else f", after reducing by {-p.additional_tenure} month(s)" if p.additional_tenure < 0 else "")  # type: ignore[operator]
        after_text = (f"{start} the EMI is {format_inr(after)} (recalculated), repaying the loan in {total - end} "
                      f"instalments{added}: {total} instalments in all.")
    elif p.emi_after_basis == "CUSTOM":
        after_text = (f"{start} the EMI is {format_inr(after)} (the EMI entered), and the tenure extends until the "
                      f"loan is repaid: {total} instalments in all.")
    else:
        after_text = (f"{start} the EMI returns to {format_inr(after)}, and the tenure extends until the loan is "
                      f"repaid: {total} instalments in all.")
    notes.append(f"Reduced EMI of {format_inr(p.reduced_emi)} applies to instalments {first}–{end} "
                 f"({_d(schedule.rows[pre].due_date)} to {_d(schedule.rows[end - 1].due_date)}); {after_text}")
    return notes


def _resolve_tenure(principal: Decimal, rate: Decimal, existing_n: int, first_due: date,
                    loan: LoanState, policy: SchemePolicy, p: ProposalInput) -> tuple[int, Optional[Decimal]]:
    """Return (instalments, emi_or_None). EMI is None when it must be computed."""
    if p.tenure_mode == "ADDITIONAL_TENURE":
        add = int(p.additional_tenure)  # type: ignore[arg-type]
        if existing_n + add <= 0:
            raise EngineError("Resulting tenure must be positive", code="INVALID_TENURE", field="additional_tenure")
        return existing_n + add, None
    if p.tenure_mode == "KEEP_TENURE":
        return existing_n, None
    if p.tenure_mode == "MATURITY_DATE":
        return instalments_until(first_due, p.proposed_maturity_date, loan.frequency), None  # type: ignore[arg-type]
    emi = money(D(p.proposed_emi, "proposed_emi"))
    t = calculate_tenure(principal, rate, emi, loan.frequency)
    return t.instalments, emi


# ---------------------------------------------------------------- rescheduling

def build_rescheduling(loan: LoanState, policy: SchemePolicy, proposal: ProposalInput,
                       existing: Optional[ScenarioResult] = None) -> ScenarioResult:
    if policy.scheme_type != "RESCHEDULING":
        raise EngineError("Scheme is not a rescheduling scheme", code="SCHEME_TYPE_MISMATCH")
    existing = existing or build_existing(loan)
    first_due = proposal.next_due_date or loan.next_due_date
    rate = policy.resolve_rate(loan.interest_rate)
    principal = money(loan.principal_outstanding)
    schedule, after = _proposed_schedule(principal, rate, existing.remaining_tenure, first_due, loan, policy, proposal)
    s = schedule.summary
    assert s is not None
    violations = check_eligibility(loan, policy, proposal.evaluation_date)
    violations += _policy_checks(policy, existing.remaining_tenure, s.instalments, after or s.regular_emi)
    violations += _reduced_period_checks(policy, proposal)
    violations += _moratorium_checks(policy, proposal)
    if s.regular_emi >= existing.emi:
        violations.append(Violation("EMI_NOT_REDUCED",
                                    "Proposed EMI is not lower than the existing EMI; rescheduling provides no monthly relief.",
                                    "WARNING"))
    overdue = loan.total_overdue
    notes = _stepped_notes(schedule, proposal, after, policy)
    if overdue > 0:
        notes.append("Under rescheduling the overdue amount is not added to the loan; it remains payable separately.")
    if rate != loan.interest_rate:
        notes.append(f"Interest rate changes from {loan.interest_rate}% to {rate}% under the scheme policy.")
    return ScenarioResult(
        scenario_type="RESCHEDULING",
        principal_outstanding=principal,
        interest_rate=rate,
        emi=s.regular_emi,
        remaining_tenure=s.instalments,
        total_future_interest=s.total_interest,
        total_scheduled_payments=s.total_payment,
        overdue_total=overdue,
        overdue_capitalised=ZERO,
        overdue_payable_separately=overdue,
        processing_fee=ZERO,
        total_future_repayment=money(s.total_payment + overdue),
        maturity_date=s.maturity_date,
        schedule=schedule,
        component_breakdown=[
            {"component": c, "label": COMPONENT_LABELS[c], "amount": str(loan.overdues.get(c, ZERO)),
             "eligible": False, "capitalised": "0.00", "payable_separately": str(loan.overdues.get(c, ZERO))}
            for c in OVERDUE_COMPONENTS
        ],
        violations=violations,
        notes=notes,
        inputs=_proposal_dict(proposal, first_due),
        **_stepped_fields(schedule, proposal, after, policy),
    )


# ---------------------------------------------------------------- restructuring

def processing_fee(policy: SchemePolicy, base: Decimal) -> Decimal:
    fee = base * policy.processing_fee_pct / HUNDRED + policy.processing_fee_flat
    if policy.processing_fee_min is not None and fee < policy.processing_fee_min and fee > 0:
        fee = policy.processing_fee_min
    if policy.processing_fee_max is not None and fee > policy.processing_fee_max:
        fee = policy.processing_fee_max
    fee = fee * (1 + policy.processing_fee_tax_pct / HUNDRED)
    return money(fee)


def build_restructuring(loan: LoanState, policy: SchemePolicy, proposal: ProposalInput,
                        existing: Optional[ScenarioResult] = None) -> ScenarioResult:
    if policy.scheme_type != "RESTRUCTURING":
        raise EngineError("Scheme is not a restructuring scheme", code="SCHEME_TYPE_MISMATCH")
    existing = existing or build_existing(loan)
    breakdown = []
    eligible_total = ZERO
    for c in OVERDUE_COMPONENTS:
        amt = loan.overdues.get(c, ZERO)
        is_eligible = c in policy.eligible_components
        cap = amt if is_eligible else ZERO
        eligible_total += cap
        breakdown.append({"component": c, "label": COMPONENT_LABELS[c], "amount": str(amt),
                          "eligible": is_eligible, "capitalised": str(money(cap)),
                          "payable_separately": str(money(amt - cap))})
    eligible_total = money(eligible_total)
    not_eligible = money(loan.total_overdue - eligible_total)
    revised_principal = money(loan.principal_outstanding + eligible_total)
    rate = policy.resolve_rate(loan.interest_rate)
    first_due = proposal.next_due_date or loan.next_due_date
    schedule, after = _proposed_schedule(revised_principal, rate, existing.remaining_tenure, first_due, loan, policy, proposal)
    s = schedule.summary
    assert s is not None
    fee = processing_fee(policy, revised_principal)
    violations = check_eligibility(loan, policy, proposal.evaluation_date)
    violations += _policy_checks(policy, existing.remaining_tenure, s.instalments, after or s.regular_emi)
    violations += _reduced_period_checks(policy, proposal)
    violations += _moratorium_checks(policy, proposal)
    if loan.total_overdue == 0:
        violations.append(Violation("NO_OVERDUE", "Loan has no overdue amount; restructuring capitalises nothing.", "WARNING"))
    if policy.approval_authority_limit is not None and revised_principal > policy.approval_authority_limit:
        violations.append(Violation("ABOVE_APPROVAL_LIMIT",
                                    f"Revised principal exceeds the approval authority limit of {format_inr(policy.approval_authority_limit)}; "
                                    "escalation to a higher authority is required.", "WARNING"))
    notes = _stepped_notes(schedule, proposal, after, policy)
    if not_eligible > 0:
        notes.append(f"Overdue components not eligible for capitalisation ({format_inr(not_eligible)}) remain payable separately.")
    if fee > 0:
        notes.append(f"Processing fee of {format_inr(fee)} is payable separately and is not added to the loan.")
    if rate != loan.interest_rate:
        notes.append(f"Interest rate changes from {loan.interest_rate}% to {rate}% under the scheme policy.")
    return ScenarioResult(
        scenario_type="RESTRUCTURING",
        principal_outstanding=revised_principal,
        interest_rate=rate,
        emi=s.regular_emi,
        remaining_tenure=s.instalments,
        total_future_interest=s.total_interest,
        total_scheduled_payments=s.total_payment,
        overdue_total=loan.total_overdue,
        overdue_capitalised=eligible_total,
        overdue_payable_separately=not_eligible,
        processing_fee=fee,
        total_future_repayment=money(s.total_payment + not_eligible + fee),
        maturity_date=s.maturity_date,
        schedule=schedule,
        component_breakdown=breakdown,
        violations=violations,
        notes=notes,
        inputs={**_proposal_dict(proposal, first_due), "existing_principal": str(money(loan.principal_outstanding))},
        **_stepped_fields(schedule, proposal, after, policy),
    )


def _proposal_dict(p: ProposalInput, first_due: date) -> dict[str, Any]:
    return {
        "tenure_mode": p.tenure_mode,
        "proposed_emi": str(p.proposed_emi) if p.proposed_emi is not None else None,
        "additional_tenure": p.additional_tenure,
        "proposed_maturity_date": p.proposed_maturity_date.isoformat() if p.proposed_maturity_date else None,
        "first_due_date": first_due.isoformat(),
        "reduced_emi": str(p.reduced_emi) if p.reduced_emi is not None else None,
        "reduced_emi_months": p.reduced_emi_months,
        "moratorium_months": p.moratorium_months,
        "moratorium_emi_basis": p.moratorium_emi_basis if p.tenure_mode == "MORATORIUM" else None,
        "emi_after_basis": p.emi_after_basis if p.tenure_mode == "REDUCED_EMI_PERIOD" else None,
    }
