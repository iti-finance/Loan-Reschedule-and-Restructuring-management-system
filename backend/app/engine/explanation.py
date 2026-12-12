"""Borrower-friendly explanation generated strictly from calculation results.

No numbers are invented: every figure in the text comes from the ScenarioResult /
Comparison objects. Wording avoids claims such as "interest savings" unless the
total interest actually falls.
"""
from __future__ import annotations

from decimal import Decimal

from .comparison import Comparison
from .decimal_utils import ZERO, format_inr  # noqa: F401  format_inr is re-exported for existing importers
from .scenarios import ScenarioResult


def _months(n: int) -> str:
    return f"{n} month" + ("" if abs(n) == 1 else "s")


def _fmt_date(d) -> str:
    return d.strftime("%d %b %Y") if d else "-"


def _instalments_at(rows, start: int, level: Decimal) -> str:
    """The instalments from ``start`` on, stated exactly: "28 instalments of ₹14,220" or, when the last one differs,
    "27 instalments of ₹14,220 and a final instalment of ₹12,731" (no vague "the last one may be smaller")."""
    n = len(rows) - start
    last = rows[-1].emi if rows else level
    if n > 1 and last != level:
        return (f"{n - 1} instalment{'s' if n - 1 != 1 else ''} of {format_inr(level)} "
                f"and a final instalment of {format_inr(last)}")
    return f"{n} instalment{'s' if n != 1 else ''} of {format_inr(level)}"


def _reduced_period_text(existing: ScenarioResult, proposed: ScenarioResult, comp: Comparison) -> tuple[str, str]:
    """A temporary reduced EMI or a moratorium, as (the relief period, what happens after it), with dates and amounts."""
    k = proposed.reduced_emi_months
    rows = proposed.schedule.rows if proposed.schedule else []
    until = f" (up to {_fmt_date(rows[k - 1].due_date)})" if len(rows) >= k else ""
    after = proposed.emi_after_period
    resume = ""
    if proposed.moratorium_months:
        relief = f"You will not have to pay any EMI for the next {_months(k)}{until}."
        if proposed.moratorium_interest_amount > 0:
            relief += (f" Interest of {format_inr(proposed.moratorium_interest_amount)} will still accrue in this period "
                       f"and will be added to your loan outstanding.")
        if after is not None and len(rows) > k:
            level = (f"your regular monthly EMI of {format_inr(after)} will resume" if after == existing.emi
                     else f"your EMI will be {format_inr(after)} (currently {format_inr(existing.emi)})")
            resume = f"From {_fmt_date(rows[k].due_date)}, {level}. You will pay {_instalments_at(rows, k, after)}."
        return relief, resume
    pre = proposed.pre_moratorium_months      # a moratorium ahead of the reduced period
    end = pre + k
    if pre:
        relief = f"You will not have to pay any EMI for the next {_months(pre)} (up to {_fmt_date(rows[pre - 1].due_date)})."
        if proposed.moratorium_interest_amount > 0:
            relief += (f" Interest of {format_inr(proposed.moratorium_interest_amount)} will still accrue in this period "
                       f"and will be added to your loan outstanding.")
        until = f" (up to {_fmt_date(rows[end - 1].due_date)})" if len(rows) >= end else ""
        relief += f" After that, for {k} instalments{until}, your EMI will be {format_inr(proposed.emi)} instead of {format_inr(existing.emi)}"
    else:
        relief = (f"For the first {k} instalments{until}, your EMI will be {format_inr(proposed.emi)} "
                  f"instead of {format_inr(existing.emi)}")
    relief += (f", which is {format_inr(comp.emi_reduction)} less for each of those instalments." if comp.emi_reduction > 0 else ".")
    if after is not None and len(rows) > end:
        level = (f"your EMI returns to {format_inr(after)}" if after == existing.emi
                 else f"your EMI will be {format_inr(after)} (currently {format_inr(existing.emi)})")
        resume = f"From {_fmt_date(rows[end].due_date)}, {level}: you will pay {_instalments_at(rows, end, after)}."
    return relief, resume


def generate_explanation(existing: ScenarioResult, proposed: ScenarioResult, comp: Comparison) -> str:
    """Plain text in three sections. Conventions (also used by the UI and the PDF): a line starting "# " is a section
    heading; a line starting "Note:" is a footnote. Amounts and dates are emphasised when displayed."""
    now: list[str] = []        # what changes immediately
    schedule: list[str] = []   # the revised schedule
    cost: list[str] = []       # total cost
    stepped = proposed.reduced_emi_months > 0
    relief = resume = ""
    if stepped:
        relief, resume = _reduced_period_text(existing, proposed, comp)
    if proposed.scenario_type == "RESTRUCTURING":
        whole = (existing.overdue_total > 0 and proposed.overdue_capitalised == existing.overdue_total
                 and proposed.overdue_payable_separately <= 0)
        if whole:   # all of it moves into the loan: one sentence, the amount once
            now.append(f"Your overdue balance of {format_inr(existing.overdue_total)} will be added to your loan "
                       f"outstanding, so you do not have to pay it at once. "
                       f"Your revised loan outstanding will be {format_inr(proposed.principal_outstanding)}.")
        else:
            if existing.overdue_total > 0:
                now.append(f"Your loan currently has an overdue balance of {format_inr(existing.overdue_total)}.")
            if proposed.overdue_capitalised > 0:
                now.append(
                    f"Under the proposed restructuring, {format_inr(proposed.overdue_capitalised)} of this balance will be "
                    f"added to your loan outstanding, so you do not have to pay that amount at once. "
                    f"Your revised loan outstanding will be {format_inr(proposed.principal_outstanding)}.")
            if proposed.overdue_payable_separately > 0:
                now.append(f"The remaining overdue of {format_inr(proposed.overdue_payable_separately)} is not added to the "
                           f"loan and will still need to be paid separately.")
        if stepped:
            now.append(relief)
        else:
            rows = proposed.schedule.rows if proposed.schedule else []
            schedule.append(f"Your current EMI is {format_inr(existing.emi)}. "
                            + (f"Under the new schedule you will pay {_instalments_at(rows, 0, proposed.emi)}."
                               if rows else f"Your new EMI will be {format_inr(proposed.emi)} "
                                            f"for {_months(proposed.remaining_tenure)}."))
    else:
        if stepped:
            now.append(f"Your current monthly EMI is {format_inr(existing.emi)}. Under the proposed rescheduling: {relief}")
        elif comp.emi_reduction > 0:
            now.append(f"Your current monthly EMI is {format_inr(existing.emi)}. Under the proposed rescheduling, your EMI "
                       f"will reduce to {format_inr(proposed.emi)}. This means you will pay {format_inr(comp.emi_reduction)} "
                       f"less every month ({comp.emi_reduction_pct}% lower), which can make monthly repayment easier.")
        elif comp.emi_reduction < 0:
            now.append(f"Your current monthly EMI is {format_inr(existing.emi)}. Under the proposed rescheduling, your EMI "
                       f"will increase to {format_inr(proposed.emi)}.")
        else:
            now.append(f"Your monthly EMI of {format_inr(existing.emi)} remains the same under the proposed rescheduling.")
        if proposed.overdue_payable_separately > 0:
            now.append(f"Your existing overdue amount of {format_inr(proposed.overdue_payable_separately)} is not "
                       f"included in this change and still needs to be paid.")
    if resume:
        schedule.append(resume)

    # repayment period
    if comp.additional_tenure > 0:
        schedule.append(f"Your repayment period will increase by {_months(comp.additional_tenure)}. "
                        f"Your last EMI will now be due on {_fmt_date(proposed.maturity_date)} "
                        f"instead of {_fmt_date(existing.maturity_date)}.")
    elif comp.additional_tenure < 0:
        schedule.append(f"Your repayment period will reduce by {_months(-comp.additional_tenure)}; "
                        f"your last EMI will be due on {_fmt_date(proposed.maturity_date)}.")
    else:
        schedule.append(f"Your repayment period stays the same, ending on {_fmt_date(proposed.maturity_date)}.")

    # interest — never call an increase a saving
    if comp.additional_interest > 0:
        cost.append(f"Because you will be repaying over a longer period"
                    + (" and on a higher outstanding amount" if proposed.overdue_capitalised > 0 else "")
                    + f", the total interest you pay from now on will increase by {format_inr(comp.additional_interest)} "
                    f"(from {format_inr(existing.total_future_interest)} to {format_inr(proposed.total_future_interest)}).")
    elif comp.additional_interest < 0:
        cost.append(f"The total interest you pay from now on will reduce by {format_inr(-comp.additional_interest)}.")
    else:
        cost.append("The total interest you pay from now on does not change.")

    if proposed.processing_fee > 0:
        cost.append(f"A processing fee of {format_inr(proposed.processing_fee)} applies.")

    # total: both figures are all remaining EMIs plus the overdue (paid separately or through the loan)
    total = "the total remaining amount you will pay, including your current overdue,"
    if comp.total_repayment_difference > 0 and comp.total_repayment_difference == comp.additional_interest:
        # the whole increase is that extra interest, already stated above: give the totals, not the amount again
        cost.append(f"Overall, {total} will be {format_inr(proposed.total_future_repayment)} instead of "
                    f"{format_inr(existing.total_future_repayment)} under your current loan; the difference is that "
                    f"extra interest. The benefit of this arrangement is lower monthly pressure, not a lower total cost.")
    elif comp.total_repayment_difference > 0:
        cost.append(f"Overall, {total} will be {format_inr(proposed.total_future_repayment)}, which is "
                    f"{format_inr(comp.total_repayment_difference)} more than under your current loan "
                    f"({format_inr(existing.total_future_repayment)}). "
                    f"The benefit of this arrangement is lower monthly pressure, not a lower total cost.")
    elif comp.total_repayment_difference < 0:
        cost.append(f"Overall, {total} will be {format_inr(proposed.total_future_repayment)}, which is "
                    f"{format_inr(-comp.total_repayment_difference)} less than under your current loan "
                    f"({format_inr(existing.total_future_repayment)}).")
    else:
        cost.append(f"Overall, {total} stays at {format_inr(proposed.total_future_repayment)}.")
    if comp.emi_reduction > 0:
        # the credit-record benefit of an affordable EMI; worded so it promises nothing about how the change itself is reported
        cost[-1] += (" With an EMI that fits your budget, you can stay regular with your payments and avoid new overdue "
                     "days being reported to credit bureaus such as CIBIL. Keeping your payments regular is the best way "
                     "to look after your credit record.")

    relief_now = comp.emi_reduction > 0 or proposed.overdue_capitalised > 0 or stepped
    kind = "restructuring" if proposed.scenario_type == "RESTRUCTURING" else "rescheduling"
    # framing first, so the letter does not open on the arrears
    out: list[str] = [f"Here is a summary of the proposed {kind} of your loan, showing how your upcoming payments "
                      f"and your total cost would change."]
    next_steps = ["If you would like to go ahead, or have any questions, please contact your branch. The new terms "
                  "apply only after the proposal is approved and you have accepted it in writing."]
    for title, paras in (("Immediate relief" if relief_now else "What changes now", now),
                         ("Revised schedule", schedule), ("Total cost", cost), ("Next steps", next_steps)):
        if paras:
            out.append(f"# {title}")
            out.extend(paras)
    out.append("Note: This proposal is indicative and is subject to our company's internal approval and final terms.")
    return "\n\n".join(out)


_HEADLINES = {
    "RELIEF_AT_HIGHER_TOTAL_COST": "Improves affordability; does not save money overall.",
    "RELIEF_WITHOUT_HIGHER_TOTAL_COST": "Improves affordability without increasing the total repayable.",
    "NO_RELIEF_HIGHER_COST": "Not financially favourable: no EMI relief and a higher total repayable.",
    "HIGHER_EMI_LOWER_TOTAL_COST": "Lower total repayable, without monthly relief.",
    "NO_MATERIAL_CHANGE": "No material change in EMI or total repayable.",
}


def _headline(code: str) -> str:
    return _HEADLINES.get(code, "")


def _takeaways(existing: ScenarioResult, proposed: ScenarioResult, comp: Comparison) -> list[dict]:
    """Three labelled, number-carrying lines for the dashboard: short-term relief, long-term cost, tenure."""
    k = proposed.reduced_emi_months
    after = proposed.emi_after_period
    s = "s" if k != 1 else ""
    # Short-term relief
    pre = proposed.pre_moratorium_months
    if proposed.moratorium_months and after is not None:
        relief = f"No EMI for {k} instalment{s} (EMI {format_inr(ZERO)} instead of {format_inr(existing.emi)})"
    elif pre and after is not None:
        relief = (f"No EMI for {pre} instalment{'s' if pre != 1 else ''}, then an EMI of {format_inr(proposed.emi)} "
                  f"instead of {format_inr(existing.emi)} for {k} instalment{s}")
    elif k and after is not None and comp.emi_reduction > 0:
        relief = f"EMI of {format_inr(proposed.emi)} instead of {format_inr(existing.emi)} for {k} instalment{s}"
    elif comp.emi_reduction > 0:
        relief = (f"EMI reduces by {format_inr(comp.emi_reduction)} ({comp.emi_reduction_pct}%) "
                  f"to {format_inr(proposed.emi)}")
    elif comp.emi_reduction < 0:
        relief = f"No monthly relief: EMI rises to {format_inr(proposed.emi)}"
    else:
        relief = f"No monthly relief: EMI stays at {format_inr(proposed.emi)}"
    if proposed.overdue_capitalised > 0:
        relief += (f"; the overdue of {format_inr(proposed.overdue_capitalised)} is moved into the loan "
                   "and is no longer payable separately")
    # Long-term cost
    if comp.additional_interest > 0:
        cost = f"Total interest increases by {format_inr(comp.additional_interest)}"
        if (proposed.moratorium_months or pre) and proposed.moratorium_interest_amount > 0:
            cost += f", including {format_inr(proposed.moratorium_interest_amount)} accrued during the moratorium"
    elif comp.additional_interest < 0:
        cost = f"Total interest reduces by {format_inr(-comp.additional_interest)}"
    else:
        cost = "Total interest does not change"
    if proposed.processing_fee > 0:
        cost += f"; a processing fee of {format_inr(proposed.processing_fee)} applies"
    # Tenure
    n = comp.additional_tenure
    span = f"{proposed.remaining_tenure} remaining instalments instead of {existing.remaining_tenure}"
    if n > 0:
        tenure = f"Loan runs {n} instalment{'s' if n != 1 else ''} longer ({span})"
    elif n < 0:
        tenure = f"Loan ends {-n} instalment{'s' if n != -1 else ''} sooner ({span})"
    else:
        tenure = f"Tenure unchanged ({proposed.remaining_tenure} remaining instalments)"
    if after is not None:
        tenure += f", at {format_inr(after)} per instalment after the {'moratorium' if proposed.moratorium_months else 'reduced period'}"
    return [
        {"label": "Short-term relief", "text": relief + "."},
        {"label": "Long-term cost", "text": cost + "."},
        {"label": "Tenure", "text": tenure + "."},
    ]


def _then(after: Decimal, existing: ScenarioResult) -> str:
    """What the EMI does after a relief period: "returns to ₹X" (the current EMI) or "is ₹Y"."""
    return f"returns to {format_inr(after)}" if after == existing.emi else f"is {format_inr(after)}"


def benefit_dashboard(existing: ScenarioResult, proposed: ScenarioResult, comp: Comparison) -> dict:
    """Numbers + plain-language conclusions for the Borrower Benefit Dashboard."""
    def conc(value: Decimal, better: str, worse: str, same: str) -> str:
        return better if value < 0 else worse if value > 0 else same

    k = proposed.reduced_emi_months
    after = proposed.emi_after_period
    affordability = conc(-comp.emi_reduction, "Improves — EMI is lower.", "Worsens — EMI is higher.", "No change in EMI.")
    pre = proposed.pre_moratorium_months
    if proposed.moratorium_months and after is not None:
        affordability = (f"Improves for the first {k} instalments — no EMI (moratorium); "
                         f"the EMI is then {format_inr(after)}.")
    elif pre and after is not None:
        affordability = (f"Improves for the first {pre + k} instalments — no EMI for {pre} (moratorium), then a lower EMI "
                         f"for {k}; it then {_then(after, existing)}.")
    elif k and after is not None and comp.emi_reduction > 0:
        affordability = (f"Improves for the first {k} instalments — EMI is lower; "
                         f"it then {_then(after, existing)}.")
    # Cash the borrower need not find in the near term: overdue moved into the loan, plus the EMI not paid
    # (or the part of it reduced) over a temporary relief period. None when neither applies.
    saving = max(comp.emi_reduction, ZERO)
    relief_months = k if (k and after is not None) else 0
    near_term = proposed.overdue_capitalised + saving * relief_months
    if pre and after is not None:
        near_term += existing.emi * pre       # no EMI at all during the moratorium ahead of the reduced period
    near_term_relief = near_term if near_term > 0 else None
    return {
        "reduced_emi_months": k,
        "moratorium_months": proposed.moratorium_months,
        "pre_moratorium_months": pre,
        "near_term_relief": str(near_term_relief) if near_term_relief is not None else None,
        "headline": _headline(comp.verdict_code),
        "takeaways": _takeaways(existing, proposed, comp),
        "emi_after_period": str(after) if after is not None else None,
        "current_emi": str(existing.emi),
        "proposed_emi": str(proposed.emi),
        "monthly_saving": str(max(comp.emi_reduction, ZERO)),
        "emi_reduction_pct": str(comp.emi_reduction_pct),
        "additional_repayment_period": comp.additional_tenure,
        "existing_future_interest": str(existing.total_future_interest),
        "proposed_future_interest": str(proposed.total_future_interest),
        "additional_interest_cost": str(max(comp.additional_interest, ZERO)),
        "existing_future_repayment": str(existing.total_future_repayment),
        "proposed_future_repayment": str(proposed.total_future_repayment),
        "conclusions": {
            "monthly_affordability": affordability,
            "total_interest": conc(comp.additional_interest, "Total interest reduces.",
                                   "Total interest increases.", "No change in total interest."),
            "repayment_period": conc(Decimal(comp.additional_tenure), "Repayment period is shorter.",
                                     "Repayment period is longer.", "Repayment period unchanged."),
            "overall": comp.verdict,
        },
        "verdict_code": comp.verdict_code,
    }
