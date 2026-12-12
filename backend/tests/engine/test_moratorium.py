"""Moratorium (MORATORIUM): no EMI for N months, interest capitalised per scheme policy, then the remaining
EMIs (plus any additional months)."""
from datetime import date
from decimal import Decimal

import pytest

from app.engine.core import generate_moratorium_schedule
from app.engine.decimal_utils import format_inr, money
from app.engine.policy import SchemePolicy
from app.engine.scenarios import ProposalInput
from app.engine.simulate import run_scenario
from app.engine.types import EngineError

from .test_scenarios import make_loan

ALLOWED = SchemePolicy.from_config("RESCHEDULING", {"allow_moratorium": True, "max_moratorium_months": 6})
ALLOWED_RESTR = SchemePolicy.from_config("RESTRUCTURING", {
    "allow_moratorium": True, "eligible_components": ["OVERDUE_PRINCIPAL", "OVERDUE_INTEREST"]})


def mora(months=3, extra=None):
    return ProposalInput("MORATORIUM", moratorium_months=months, additional_tenure=extra)


def test_schedule_capitalises_interest_then_repays():
    s, after = generate_moratorium_schedule(Decimal("100000"), Decimal("12"), date(2027, 1, 5), 3, 12)
    # 1% a month, compounded into the outstanding: 1000.00, 1010.00, 1020.10
    assert [r.emi for r in s.rows[:3]] == [Decimal("0.00")] * 3
    assert [r.interest_component for r in s.rows[:3]] == [Decimal("1000.00"), Decimal("1010.00"), Decimal("1020.10")]
    assert [r.principal_component for r in s.rows[:3]] == [Decimal("-1000.00"), Decimal("-1010.00"), Decimal("-1020.10")]
    assert s.rows[2].closing_principal == Decimal("103030.10")
    assert len(s.rows) == 15 and s.rows[3].instalment_no == 4 and s.rows[3].due_date == date(2027, 4, 5)
    assert s.rows[3].emi == after and s.rows[-1].closing_principal == 0
    for a, b in zip(s.rows, s.rows[1:]):
        assert b.opening_principal == a.closing_principal
    # principal repaid nets to the original loan; payments = principal + all interest (moratorium included)
    assert sum(r.principal_component for r in s.rows) == Decimal("100000.00")
    assert s.summary.total_payment == s.summary.total_principal + s.summary.total_interest
    assert s.rows[-1].cumulative_interest == s.summary.total_interest


def test_unknown_interest_treatment_is_refused():
    with pytest.raises(EngineError):
        SchemePolicy.from_config("RESCHEDULING", {"allow_moratorium": True, "moratorium_interest": "WAIVE"})


def test_rescheduling_moratorium_keeps_emi_count_and_extends_maturity():
    loan = make_loan()
    r = run_scenario(loan, ALLOWED, mora(3))
    pr, comp, ex = r["proposed"], r["comparison"], r["existing"]
    assert pr.emi == Decimal("0.00") and pr.moratorium_months == 3 and pr.reduced_emi_months == 3
    assert pr.moratorium_interest == "CAPITALISE" and pr.moratorium_interest_amount > 0
    assert pr.remaining_tenure == ex.remaining_tenure + 3        # same EMIs, starting 3 months later
    assert pr.emi_after_period > ex.emi                          # capitalised interest raises the EMI
    assert pr.schedule.rows[3].emi == pr.emi_after_period
    assert comp.additional_tenure == 3
    assert not [v for v in pr.violations if v.severity == "ERROR"]
    assert "EMI_NOT_REDUCED" not in {v.code for v in pr.violations}
    assert any("Moratorium: no EMI" in n for n in pr.notes)
    assert "moratorium" in comp.verdict.lower()
    # amounts in text are in Indian digit grouping, e.g. "₹39,630", never raw "39630.00"
    assert format_inr(pr.emi_after_period) in comp.verdict and str(pr.emi_after_period) not in comp.verdict


def test_additional_months_after_moratorium_lower_the_emi():
    loan = make_loan()
    base = run_scenario(loan, ALLOWED, mora(3))["proposed"]
    longer = run_scenario(loan, ALLOWED, mora(3, 12))["proposed"]
    assert longer.remaining_tenure == base.remaining_tenure + 12
    assert longer.emi_after_period < base.emi_after_period


def test_scheme_rules():
    loan = make_loan()
    off = SchemePolicy.from_config("RESCHEDULING", {})
    assert "MORATORIUM_NOT_PERMITTED" in {v.code for v in run_scenario(loan, off, mora(3))["proposed"].violations}
    assert "MORATORIUM_ABOVE_MAX" in {v.code for v in run_scenario(loan, ALLOWED, mora(9))["proposed"].violations}
    capped = SchemePolicy.from_config("RESCHEDULING", {"allow_moratorium": True, "max_additional_tenure": 2})
    # the moratorium months count towards the tenure extension
    assert "TENURE_ABOVE_MAX" in {v.code for v in run_scenario(loan, capped, mora(3))["proposed"].violations}


def test_restructuring_capitalises_overdues_and_moratorium_interest():
    loan = make_loan()
    pr = run_scenario(loan, ALLOWED_RESTR, mora(2))["proposed"]
    assert pr.overdue_capitalised > 0
    assert pr.schedule.rows[0].opening_principal == pr.principal_outstanding
    assert pr.schedule.rows[1].closing_principal == pr.principal_outstanding + pr.moratorium_interest_amount


def test_contractual_emi_after_moratorium_extends_tenure():
    loan = make_loan()
    recalc = run_scenario(loan, ALLOWED, mora(3))["proposed"]
    pr = run_scenario(loan, ALLOWED, ProposalInput("MORATORIUM", moratorium_months=3,
                                                   moratorium_emi_basis="CONTRACTUAL"))["proposed"]
    assert pr.emi == Decimal("0.00") and pr.emi_after_period == Decimal(str(loan.emi)).quantize(Decimal("0.01"))
    assert all(r.emi == pr.emi_after_period for r in pr.schedule.rows[3:-1])
    assert pr.schedule.rows[-1].closing_principal == 0 and pr.schedule.rows[-1].emi <= pr.emi_after_period
    # the capitalised interest is repaid at the same EMI, so it takes longer than the recalculated option
    assert pr.remaining_tenure > recalc.remaining_tenure
    assert sum(r.principal_component for r in pr.schedule.rows) == pr.principal_outstanding
    assert pr.inputs["moratorium_emi_basis"] == "CONTRACTUAL"
    assert any("contractual EMI" in n for n in pr.notes)
    # the note's instalment count reconciles with "Remaining instalments" (moratorium included), dates as 15 Feb 2027
    note = next(n for n in pr.notes if n.startswith("Moratorium"))
    assert f"{pr.remaining_tenure - 3} repayment instalments after the 3 moratorium instalments, {pr.remaining_tenure} in all" in note
    assert pr.schedule.rows[2].due_date.strftime("%d %b %Y") in note and pr.schedule.rows[2].due_date.isoformat() not in note


def test_explanation_sections_and_wording():
    from app.services.documents import _emphasise, explanation_blocks
    r = run_scenario(make_loan(), ALLOWED_RESTR, ProposalInput("MORATORIUM", moratorium_months=3,
                                                                moratorium_emi_basis="CONTRACTUAL"))
    text = r["explanation"]
    blocks = explanation_blocks(text)
    assert [t for k, t in blocks if k == "heading"] == ["Immediate relief", "Revised schedule", "Total cost", "Next steps"]
    assert blocks[0] == ("para", blocks[0][1]) and blocks[0][1].startswith("Here is a summary of the proposed")
    assert "may be smaller" not in text and "instalment" in text
    assert blocks[-1][0] == "note" and "indicative" in blocks[-1][1]
    # the EMI after the moratorium equals the current EMI, so no robotic "(currently ...)" repeat
    assert "your regular monthly EMI of" in text and "will resume" in text and "(currently" not in text
    assert "overdue dues" not in text and "including your current overdue" in text
    # PDF markup: amounts / dates bold, markup characters escaped
    assert _emphasise("Pay ₹36,700 by 15 Feb 2027 <ok> & done").count("<b>") == 2
    assert "&lt;ok&gt; &amp; done" in _emphasise("<ok> & done")


def test_custom_emi_after_moratorium():
    loan = make_loan()
    p = ProposalInput("MORATORIUM", moratorium_months=3, moratorium_emi_basis="CUSTOM",
                      proposed_emi=Decimal(str(loan.emi)) * 2, additional_tenure=12)
    pr = run_scenario(loan, ALLOWED, p)["proposed"]
    assert pr.emi_after_period == money(Decimal(str(loan.emi)) * 2)
    assert p.additional_tenure == 0                       # not used with a fixed EMI
    assert pr.schedule.rows[3].emi == pr.emi_after_period and pr.schedule.rows[-1].closing_principal == 0
    with pytest.raises(EngineError):                     # EMI required
        ProposalInput("MORATORIUM", moratorium_months=3, moratorium_emi_basis="CUSTOM")
    with pytest.raises(EngineError) as e:                # does not cover the interest
        run_scenario(loan, ALLOWED, ProposalInput("MORATORIUM", moratorium_months=3, moratorium_emi_basis="CUSTOM",
                                                  proposed_emi=Decimal("1")))
    assert e.value.code == "EMI_TOO_LOW"


def test_inputs_are_validated():
    with pytest.raises(EngineError):
        ProposalInput("MORATORIUM")
    with pytest.raises(EngineError):
        ProposalInput("MORATORIUM", moratorium_months=0)
    loan = make_loan()
    with pytest.raises(EngineError):   # no EMI left after the moratorium
        run_scenario(loan, ALLOWED, mora(3, -loan.remaining_instalments))
