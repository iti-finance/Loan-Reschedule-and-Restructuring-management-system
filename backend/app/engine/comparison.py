"""Existing-vs-proposed comparison and honest impact assessment.

Each metric is classified as BENEFIT, COST or NEUTRAL from the borrower's point of
view. A scheme is never labelled beneficial merely because its EMI is lower: the
overall verdict weighs monthly relief against total cost and repayment period.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Optional

from .decimal_utils import HUNDRED, ZERO, format_inr, money
from .scenarios import ScenarioResult


def _months_between(a, b) -> Optional[int]:
    if not a or not b:
        return None
    return (b.year - a.year) * 12 + (b.month - a.month)


@dataclass
class MetricDelta:
    metric: str
    label: str
    existing: str
    proposed: str
    change: str
    direction: str            # BENEFIT | COST | NEUTRAL

    def to_dict(self) -> dict:
        return self.__dict__.copy()


@dataclass
class Comparison:
    scenario_type: str
    emi_reduction: Decimal
    emi_reduction_pct: Decimal
    additional_tenure: int
    maturity_shift_months: Optional[int]
    additional_interest: Decimal
    total_repayment_difference: Decimal
    overdue_capitalised: Decimal
    metrics: list[MetricDelta] = field(default_factory=list)
    verdict: str = ""
    verdict_code: str = ""

    def to_dict(self) -> dict[str, Any]:
        m = lambda v: str(money(v))  # noqa: E731  amounts always in paise ("0.00", not "0")
        return {
            "scenario_type": self.scenario_type,
            "emi_reduction": m(self.emi_reduction),
            "emi_reduction_pct": str(self.emi_reduction_pct),
            "additional_tenure": self.additional_tenure,
            "maturity_shift_months": self.maturity_shift_months,
            "additional_interest": m(self.additional_interest),
            "total_repayment_difference": m(self.total_repayment_difference),
            "overdue_capitalised": m(self.overdue_capitalised),
            "metrics": [m.to_dict() for m in self.metrics],
            "verdict": self.verdict,
            "verdict_code": self.verdict_code,
        }


def _dir_lower_is_better(delta: Decimal) -> str:
    return "BENEFIT" if delta < 0 else "COST" if delta > 0 else "NEUTRAL"


def compare(existing: ScenarioResult, proposed: ScenarioResult) -> Comparison:
    emi_red = money(existing.emi - proposed.emi)
    emi_pct = (emi_red / existing.emi * HUNDRED).quantize(Decimal("0.01")) if existing.emi > 0 else ZERO
    add_ten = proposed.remaining_tenure - existing.remaining_tenure
    add_int = money(proposed.total_future_interest - existing.total_future_interest)
    rep_diff = money(proposed.total_future_repayment - existing.total_future_repayment)
    shift = _months_between(existing.maturity_date, proposed.maturity_date)

    m: list[MetricDelta] = []

    def add(metric, label, e, p, delta, direction):
        m.append(MetricDelta(metric, label, str(e), str(p), str(delta), direction))

    p_delta = money(proposed.principal_outstanding - existing.principal_outstanding)
    add("principal_outstanding", "Principal outstanding", existing.principal_outstanding, proposed.principal_outstanding,
        p_delta, _dir_lower_is_better(p_delta))
    sep_delta = money(proposed.overdue_payable_separately - existing.overdue_payable_separately)
    add("overdue_payable_separately", "Overdue payable separately", existing.overdue_payable_separately,
        proposed.overdue_payable_separately, sep_delta, _dir_lower_is_better(sep_delta))
    moratorium = proposed.moratorium_months > 0
    pre = proposed.pre_moratorium_months      # a moratorium ahead of a reduced EMI period
    k = proposed.reduced_emi_months
    emi_label = (f"Monthly EMI (moratorium, first {k} instalments)" if moratorium
                 else f"Monthly EMI (instalments {pre + 1}–{pre + k}, after a {pre}-instalment moratorium)"
                 if pre and k and proposed.emi_after_period is not None
                 else f"Monthly EMI (first {k} instalments)"
                 if k and proposed.emi_after_period is not None else "Monthly EMI")
    add("emi", emi_label, existing.emi, proposed.emi, money(proposed.emi - existing.emi),
        _dir_lower_is_better(proposed.emi - existing.emi))
    if proposed.emi_after_period is not None:
        d_after = money(proposed.emi_after_period - existing.emi)
        add("emi_after_period", "Monthly EMI after moratorium" if moratorium else "Monthly EMI after reduced period",
            existing.emi, proposed.emi_after_period, d_after, _dir_lower_is_better(d_after))
    r_delta = proposed.interest_rate - existing.interest_rate
    add("interest_rate", "Interest rate (% p.a.)", existing.interest_rate, proposed.interest_rate, r_delta,
        _dir_lower_is_better(r_delta))
    add("remaining_tenure", "Remaining instalments", existing.remaining_tenure, proposed.remaining_tenure, add_ten,
        "COST" if add_ten > 0 else "BENEFIT" if add_ten < 0 else "NEUTRAL")
    add("total_future_interest", "Total future interest", existing.total_future_interest,
        proposed.total_future_interest, add_int, _dir_lower_is_better(add_int))
    if proposed.processing_fee > 0:
        add("processing_fee", "Processing fee", ZERO, proposed.processing_fee, proposed.processing_fee, "COST")
    add("total_future_repayment", "Total future repayment", existing.total_future_repayment,
        proposed.total_future_repayment, rep_diff, _dir_lower_is_better(rep_diff))
    add("maturity_date", "Maturity date",
        existing.maturity_date.isoformat() if existing.maturity_date else "-",
        proposed.maturity_date.isoformat() if proposed.maturity_date else "-",
        f"{shift:+d} months" if shift is not None else "-",
        "COST" if (shift or 0) > 0 else "BENEFIT" if (shift or 0) < 0 else "NEUTRAL")

    # verdict — deliberately balanced
    lower_emi = emi_red > 0
    costs_more = rep_diff > 0
    temporary = proposed.emi_after_period is not None
    burden = (f"No EMI is payable for the first {k} instalments (moratorium)" if moratorium
              else f"No EMI is payable for the first {pre} instalments (moratorium), then a reduced EMI for {k}"
              if pre and temporary
              else f"Monthly burden reduces for the first {k} instalments"
              if temporary else "Monthly burden reduces")
    if lower_emi and costs_more:
        code, text = ("RELIEF_AT_HIGHER_TOTAL_COST",
                      f"{burden}, but the total amount repayable increases. "
                      "This improves affordability; it does not save money overall.")
    elif lower_emi and not costs_more:
        code, text = ("RELIEF_WITHOUT_HIGHER_TOTAL_COST",
                      f"{burden} without increasing the total amount repayable.")
    elif not lower_emi and costs_more:
        code, text = ("NO_RELIEF_HIGHER_COST",
                      "Monthly EMI does not reduce and the total amount repayable increases. "
                      "This proposal is not financially favourable to the borrower.")
    elif not lower_emi and rep_diff < 0:
        code, text = ("HIGHER_EMI_LOWER_TOTAL_COST",
                      "Monthly EMI is the same or higher, but the total amount repayable reduces.")
    else:
        code, text = ("NO_MATERIAL_CHANGE", "No material change in monthly EMI or total repayment.")
    if moratorium:
        text += (f" Interest of {format_inr(proposed.moratorium_interest_amount)} accrued during the moratorium is added "
                 f"to the loan; after it the EMI is {format_inr(proposed.emi_after_period)}.")  # type: ignore[arg-type]
    elif temporary:
        text += (f" After that the EMI returns to {format_inr(proposed.emi_after_period)} "  # type: ignore[arg-type]
                 "and the loan runs longer to make up the difference.")
    if proposed.overdue_capitalised > 0:
        text += (" Overdue dues are converted into the loan and repaid over time, which clears the immediate "
                 "overdue position but adds interest on that amount.")

    return Comparison(
        scenario_type=proposed.scenario_type, emi_reduction=emi_red, emi_reduction_pct=emi_pct,
        additional_tenure=add_ten, maturity_shift_months=shift, additional_interest=add_int,
        total_repayment_difference=rep_diff, overdue_capitalised=proposed.overdue_capitalised,
        metrics=m, verdict=text, verdict_code=code,
    )


def compare_schedules(existing: ScenarioResult, proposed: ScenarioResult) -> list[dict[str, Any]]:
    """Month-wise side-by-side comparison keyed by instalment number."""
    e_rows = {r.instalment_no: r for r in existing.schedule.rows}
    p_rows = {r.instalment_no: r for r in proposed.schedule.rows}
    out = []
    for n in range(1, max(len(e_rows), len(p_rows)) + 1):
        e, p = e_rows.get(n), p_rows.get(n)
        out.append({
            "instalment_no": n,
            "existing_due_date": e.due_date.isoformat() if e else None,
            "existing_emi": str(e.emi) if e else None,
            "existing_closing": str(e.closing_principal) if e else None,
            "proposed_due_date": p.due_date.isoformat() if p else None,
            "proposed_emi": str(p.emi) if p else None,
            "proposed_closing": str(p.closing_principal) if p else None,
        })
    return out
