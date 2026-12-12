"""Temporary reduced EMI (REDUCED_EMI_PERIOD): reduced EMI for N instalments, then back to the existing EMI."""
from datetime import date
from decimal import Decimal

import pytest

from app.engine.core import generate_reduced_emi_schedule
from app.engine.explanation import format_inr
from app.engine.policy import SchemePolicy
from app.engine.simulate import run_scenario
from app.engine.scenarios import ProposalInput
from app.engine.types import EngineError

from .test_scenarios import make_loan

ALLOWED = SchemePolicy.from_config("RESCHEDULING", {
    "allow_reduced_emi": True, "max_reduced_emi_months": 6, "min_reduced_emi": "2000"})
ALLOWED_RESTR = SchemePolicy.from_config("RESTRUCTURING", {
    "allow_reduced_emi": True, "eligible_components": ["OVERDUE_PRINCIPAL", "OVERDUE_INTEREST"]})


def step(emi="3000", months=6):
    return ProposalInput("REDUCED_EMI_PERIOD", reduced_emi=Decimal(emi), reduced_emi_months=months)


def test_schedule_steps_and_closes():
    s = generate_reduced_emi_schedule(Decimal("100000"), Decimal("12"), date(2027, 1, 5),
                                      Decimal("1500"), 6, Decimal("5000"))
    assert all(r.emi == Decimal("1500.00") for r in s.rows[:6])
    assert all(r.emi == Decimal("5000.00") for r in s.rows[6:-1])
    assert s.rows[-1].emi <= Decimal("5000.00")
    assert s.rows[-1].closing_principal == 0
    # continuity: each opening equals the previous closing, and principal repaid equals the loan
    for a, b in zip(s.rows, s.rows[1:]):
        assert b.opening_principal == a.closing_principal
    assert sum(r.principal_component for r in s.rows) == Decimal("100000.00")
    assert [r.due_date for r in s.rows[:2]] == [date(2027, 1, 5), date(2027, 2, 5)]


def test_reduced_emi_below_interest_is_blocked():
    # interest on 1,00,000 at 12% is 1,000 a month
    with pytest.raises(EngineError) as e:
        generate_reduced_emi_schedule(Decimal("100000"), Decimal("12"), date(2027, 1, 5), Decimal("900"), 3, Decimal("5000"))
    assert e.value.code == "REDUCED_EMI_TOO_LOW"


def test_interest_only_reduced_period_is_allowed():
    s = generate_reduced_emi_schedule(Decimal("100000"), Decimal("12"), date(2027, 1, 5), Decimal("1000"), 3, Decimal("5000"))
    assert [r.closing_principal for r in s.rows[:3]] == [Decimal("100000.00")] * 3


def test_rescheduling_reduced_period_extends_tenure_back_to_existing_emi():
    loan = make_loan()
    r = run_scenario(loan, ALLOWED, step("3000", 6))
    pr, comp = r["proposed"], r["comparison"]
    assert pr.emi == Decimal("3000.00")
    assert pr.emi_after_period == Decimal("9603.00")
    assert pr.reduced_emi_months == 6
    assert pr.schedule.rows[6].emi == Decimal("9603.00")
    assert pr.remaining_tenure > 24                      # shortfall is made up by extra instalments
    assert comp.additional_tenure == pr.remaining_tenure - 24
    assert any(m.metric == "emi_after_period" for m in comp.metrics)
    assert not pr.has_blocking_violations
    text = r["explanation"]
    assert "For the first 6 instalments" in text and format_inr("9603") in text
    assert "returns to" in r["benefit"]["conclusions"]["monthly_affordability"]


def test_scheme_limits_on_reduced_period():
    codes = lambda res: {v.code for v in res["proposed"].violations}
    assert "REDUCED_PERIOD_ABOVE_MAX" in codes(run_scenario(make_loan(), ALLOWED, step("3000", 9)))
    floor = SchemePolicy.from_config("RESCHEDULING", {"allow_reduced_emi": True, "min_reduced_emi": "3000"})
    assert "REDUCED_EMI_BELOW_MIN" in codes(run_scenario(make_loan(), floor, step("2500", 3)))
    assert "REDUCED_EMI_BELOW_MIN" not in codes(run_scenario(make_loan(), floor, step("3000", 3)))
    off = SchemePolicy.from_config("RESCHEDULING", {})
    assert "REDUCED_EMI_NOT_PERMITTED" in codes(run_scenario(make_loan(), off, step("3000", 3)))


def test_additional_tenure_limit_applies_to_reduced_period():
    pol = SchemePolicy.from_config("RESCHEDULING", {"allow_reduced_emi": True, "max_additional_tenure": 1})
    codes = {v.code for v in run_scenario(make_loan(), pol, step("3000", 6))["proposed"].violations}
    assert "TENURE_ABOVE_MAX" in codes


def test_restructuring_reduced_period_on_revised_principal():
    r = run_scenario(make_loan(), ALLOWED_RESTR, step("3000", 3))
    pr = r["proposed"]
    assert pr.principal_outstanding == Decimal("220000.00")
    assert pr.schedule.rows[0].opening_principal == Decimal("220000.00")
    assert pr.emi_after_period == Decimal("9603.00")
    assert "For the first 3 instalments" in r["explanation"]


def test_benefit_takeaways_carry_the_numbers():
    r = run_scenario(make_loan(), ALLOWED_RESTR, step("3000", 3))
    pr, comp, b = r["proposed"], r["comparison"], r["benefit"]
    assert pr.overdue_capitalised > 0
    # near-term relief = overdue moved into the loan + EMI reduction over the 3 reduced instalments
    assert Decimal(b["near_term_relief"]) == pr.overdue_capitalised + comp.emi_reduction * 3
    t = {x["label"]: x["text"] for x in b["takeaways"]}
    assert format_inr("3000") in t["Short-term relief"] and format_inr(pr.overdue_capitalised) in t["Short-term relief"]
    assert format_inr(comp.additional_interest) in t["Long-term cost"]
    assert f"{pr.remaining_tenure} remaining instalments" in t["Tenure"] and format_inr("9603") in t["Tenure"]
    assert b["headline"]


MORA_ALLOWED = SchemePolicy.from_config("RESCHEDULING", {
    "allow_reduced_emi": True, "allow_moratorium": True, "max_moratorium_months": 3})


def step_after_mora(mora=2, emi="3000", months=4):
    return ProposalInput("REDUCED_EMI_PERIOD", reduced_emi=Decimal(emi), reduced_emi_months=months, moratorium_months=mora)


def test_schedule_with_moratorium_before_reduced_period():
    s = generate_reduced_emi_schedule(Decimal("100000"), Decimal("12"), date(2027, 1, 5), Decimal("1500"), 3,
                                      Decimal("5000"), moratorium_instalments=2)
    # moratorium: no EMI, interest (1% a month) capitalised
    assert [r.emi for r in s.rows[:2]] == [Decimal("0.00")] * 2
    assert s.rows[0].closing_principal == Decimal("101000.00")
    assert s.rows[1].closing_principal == Decimal("102010.00")
    assert all(r.emi == Decimal("1500.00") for r in s.rows[2:5])
    assert all(r.emi == Decimal("5000.00") for r in s.rows[5:-1])
    assert s.rows[-1].closing_principal == 0
    for a, b in zip(s.rows, s.rows[1:]):
        assert b.opening_principal == a.closing_principal


def test_reduced_period_after_moratorium_scenario():
    r = run_scenario(make_loan(), MORA_ALLOWED, step_after_mora(2, "3000", 4))
    pr, b = r["proposed"], r["benefit"]
    assert pr.pre_moratorium_months == 2 and pr.reduced_emi_months == 4 and pr.moratorium_months == 0
    assert pr.emi == Decimal("3000.00") and pr.emi_after_period == Decimal("9603.00")
    assert [row.emi for row in pr.schedule.rows[:2]] == [Decimal("0.00")] * 2
    assert pr.schedule.rows[2].emi == Decimal("3000.00") and pr.schedule.rows[6].emi == Decimal("9603.00")
    assert pr.moratorium_interest_amount == sum(row.interest_component for row in pr.schedule.rows[:2])
    assert not pr.has_blocking_violations
    assert "instalments 3–6" in " ".join(pr.notes)
    assert "not have to pay any EMI for the next 2 months" in r["explanation"]
    assert b["pre_moratorium_months"] == 2
    assert Decimal(b["near_term_relief"]) == Decimal("9603") * 2 + r["comparison"].emi_reduction * 4
    assert pr.to_dict()["pre_moratorium_months"] == 2


def test_moratorium_before_reduced_period_follows_scheme_rules():
    codes = lambda res: {v.code for v in res["proposed"].violations}  # noqa: E731
    assert "MORATORIUM_ABOVE_MAX" in codes(run_scenario(make_loan(), MORA_ALLOWED, step_after_mora(4)))
    assert "MORATORIUM_NOT_PERMITTED" in codes(run_scenario(make_loan(), ALLOWED, step_after_mora(2)))
    # no moratorium: unaffected by the moratorium rules
    assert "MORATORIUM_NOT_PERMITTED" not in codes(run_scenario(make_loan(), ALLOWED, step("3000", 3)))


def test_recalculated_emi_after_reduced_period_keeps_maturity():
    # 24 EMIs left: 6 reduced, then 18 recalculated EMIs, so the loan still ends on its current maturity
    p = ProposalInput("REDUCED_EMI_PERIOD", reduced_emi=Decimal("3000"), reduced_emi_months=6,
                      emi_after_basis="RECALCULATED")
    r = run_scenario(make_loan(), ALLOWED, p)
    pr = r["proposed"]
    assert pr.remaining_tenure == 24 and r["comparison"].additional_tenure == 0
    assert pr.emi_after_period > Decimal("9603.00")          # the shortfall is spread over the 18 EMIs
    assert all(row.emi == pr.emi_after_period for row in pr.schedule.rows[6:-1])
    assert pr.schedule.rows[-1].closing_principal == 0
    assert "(recalculated)" in " ".join(pr.notes)
    assert "returns to" not in r["explanation"]
    # additional months and a moratorium both lengthen it
    p = ProposalInput("REDUCED_EMI_PERIOD", reduced_emi=Decimal("3000"), reduced_emi_months=6,
                      emi_after_basis="RECALCULATED", additional_tenure=6, moratorium_months=2)
    pr2 = run_scenario(make_loan(), MORA_ALLOWED, p)["proposed"]
    assert pr2.remaining_tenure == 24 + 6 + 2 and pr2.emi_after_period < pr.emi_after_period


def test_custom_emi_after_reduced_period():
    p = ProposalInput("REDUCED_EMI_PERIOD", reduced_emi=Decimal("3000"), reduced_emi_months=6,
                      emi_after_basis="CUSTOM", proposed_emi=Decimal("12000"))
    pr = run_scenario(make_loan(), ALLOWED, p)["proposed"]
    assert pr.emi_after_period == Decimal("12000.00")
    assert pr.schedule.rows[6].emi == Decimal("12000.00") and pr.schedule.rows[-1].closing_principal == 0
    # an EMI that never repays the loan is refused, pointing at the EMI entered
    with pytest.raises(EngineError) as e:
        run_scenario(make_loan(), ALLOWED, ProposalInput(
            "REDUCED_EMI_PERIOD", reduced_emi=Decimal("3000"), reduced_emi_months=6,
            emi_after_basis="CUSTOM", proposed_emi=Decimal("100")))
    assert e.value.code == "EMI_TOO_LOW" and e.value.field == "proposed_emi" and e.value.minimum is not None
    with pytest.raises(EngineError):
        ProposalInput("REDUCED_EMI_PERIOD", reduced_emi=Decimal("3000"), reduced_emi_months=6, emi_after_basis="CUSTOM")


def test_contractual_is_the_default_after_reduced_period():
    pr = run_scenario(make_loan(), ALLOWED, step("3000", 6))["proposed"]
    assert pr.emi_after_period == Decimal("9603.00")
    assert pr.inputs["emi_after_basis"] == "CONTRACTUAL"


def test_missing_inputs_rejected():
    with pytest.raises(EngineError):
        ProposalInput("REDUCED_EMI_PERIOD", reduced_emi_months=3)
    with pytest.raises(EngineError):
        ProposalInput("REDUCED_EMI_PERIOD", reduced_emi=Decimal("2000"))
