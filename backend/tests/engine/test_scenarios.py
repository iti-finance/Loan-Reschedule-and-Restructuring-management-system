"""Rescheduling / restructuring / comparison / explanation tests."""
from datetime import date
from decimal import Decimal

import pytest

from app.engine.explanation import format_inr
from app.engine.policy import SchemePolicy
from app.engine.scenarios import LoanState, ProposalInput, build_existing
from app.engine.simulate import run_scenario, serialise
from app.engine.types import EngineError


def make_loan(**kw) -> LoanState:
    base = dict(
        loan_account_number="VF0001",
        principal_outstanding=Decimal("200000"),
        interest_rate=Decimal("14"),
        emi=Decimal("9603"),
        next_due_date=date(2027, 1, 5),
        remaining_instalments=24,
        current_dpd=45,
        product_code="CV",
        overdues={
            "OVERDUE_PRINCIPAL": Decimal("15000"),
            "OVERDUE_INTEREST": Decimal("5000"),
            "PENAL_INTEREST": Decimal("1200"),
            "BOUNCE_CHARGES": Decimal("1180"),
            "OTHER_CHARGES": Decimal("0"),
        },
        as_of_date=date(2026, 12, 2),
    )
    base.update(kw)
    return LoanState(**base)


RESCHEDULE = SchemePolicy.from_config("RESCHEDULING", {"max_additional_tenure": 24})
RESTRUCTURE = SchemePolicy.from_config("RESTRUCTURING", {
    "max_additional_tenure": 36,
    "eligible_components": ["OVERDUE_PRINCIPAL", "OVERDUE_INTEREST"],
})


def test_existing_projection_flags_basis():
    ex = build_existing(make_loan())
    assert ex.schedule.basis == "COMPUTED"
    assert ex.remaining_tenure == 24
    assert ex.total_future_repayment == ex.total_scheduled_payments + Decimal("22380.00")


def test_rescheduling_additional_tenure():
    r = run_scenario(make_loan(), RESCHEDULE, ProposalInput("ADDITIONAL_TENURE", additional_tenure=12))
    ex, pr, comp = r["existing"], r["proposed"], r["comparison"]
    assert pr.remaining_tenure == 36
    assert pr.emi < ex.emi
    assert pr.principal_outstanding == ex.principal_outstanding      # nothing capitalised
    assert pr.overdue_capitalised == Decimal("0")
    assert pr.overdue_payable_separately == Decimal("22380.00")
    assert comp.additional_interest > 0
    assert comp.verdict_code == "RELIEF_AT_HIGHER_TOTAL_COST"
    assert not pr.has_blocking_violations


def test_rescheduling_explanation_never_claims_savings_when_interest_rises():
    r = run_scenario(make_loan(), RESCHEDULE, ProposalInput("ADDITIONAL_TENURE", additional_tenure=12))
    text = r["explanation"].lower()
    assert "interest saving" not in text
    assert "will increase by" in text
    assert format_inr(r["comparison"].emi_reduction) in r["explanation"]


def test_rescheduling_proposed_emi_computes_tenure_and_checks_policy():
    r = run_scenario(make_loan(), RESCHEDULE, ProposalInput("PROPOSED_EMI", proposed_emi=Decimal("4000")))
    pr = r["proposed"]
    assert pr.emi == Decimal("4000.00")
    assert pr.remaining_tenure > 48
    assert any(v.code == "TENURE_ABOVE_MAX" for v in pr.violations)
    assert pr.has_blocking_violations


def test_rescheduling_maturity_date_mode():
    r = run_scenario(make_loan(), RESCHEDULE,
                     ProposalInput("MATURITY_DATE", proposed_maturity_date=date(2029, 6, 5)))
    assert r["proposed"].remaining_tenure == 30
    assert r["proposed"].maturity_date == date(2029, 6, 5)


def test_restructuring_capitalises_only_eligible_components():
    r = run_scenario(make_loan(), RESTRUCTURE, ProposalInput("ADDITIONAL_TENURE", additional_tenure=12))
    pr = r["proposed"]
    assert pr.overdue_capitalised == Decimal("20000.00")
    assert pr.principal_outstanding == Decimal("220000.00")
    assert pr.overdue_payable_separately == Decimal("2380.00")   # penal + bounce stay outside
    penal = next(c for c in pr.component_breakdown if c["component"] == "PENAL_INTEREST")
    assert penal["eligible"] is False and penal["capitalised"] == "0.00"
    assert pr.schedule.rows[0].opening_principal == Decimal("220000.00")


def test_restructuring_with_no_eligible_components_capitalises_nothing():
    pol = SchemePolicy.from_config("RESTRUCTURING", {"eligible_components": []})
    r = run_scenario(make_loan(), pol, ProposalInput("KEEP_TENURE"))
    assert r["proposed"].principal_outstanding == Decimal("200000.00")
    assert r["proposed"].overdue_payable_separately == Decimal("22380.00")


def test_restructuring_rate_and_fee_from_policy():
    pol = SchemePolicy.from_config("RESTRUCTURING", {
        "eligible_components": ["OVERDUE_PRINCIPAL"], "interest_rate_mode": "SPREAD",
        "interest_rate_value": "1.5", "processing_fee_pct": "1"})
    r = run_scenario(make_loan(), pol, ProposalInput("KEEP_TENURE"))
    pr = r["proposed"]
    assert pr.interest_rate == Decimal("15.5")
    assert pr.processing_fee == Decimal("2150.00")       # 1% of 2,15,000
    assert pr.total_future_repayment == pr.total_scheduled_payments + pr.overdue_payable_separately + pr.processing_fee


def test_eligibility_dpd_and_product():
    pol = SchemePolicy.from_config("RESCHEDULING", {"dpd_max": 30, "eligible_products": ["TW"]})
    r = run_scenario(make_loan(), pol, ProposalInput("ADDITIONAL_TENURE", additional_tenure=6))
    codes = {v.code for v in r["proposed"].violations}
    assert {"DPD_ABOVE_MAX", "PRODUCT_NOT_ELIGIBLE"} <= codes


def _codes(loan, pol, **kw):
    r = run_scenario(loan, pol, ProposalInput("ADDITIONAL_TENURE", additional_tenure=6, **kw))
    return {v.code for v in r["proposed"].violations}


def test_validity_uses_simulation_date_not_data_date():
    pol = SchemePolicy.from_config("RESCHEDULING", {"valid_from": "2026-12-01", "valid_to": "2027-05-31"})
    old_data = make_loan(as_of_date=date(2026, 11, 28))     # LMS extract taken before the scheme started
    assert not {"SCHEME_NOT_YET_VALID", "SCHEME_EXPIRED"} & _codes(old_data, pol, evaluation_date=date(2026, 12, 4))
    assert "SCHEME_NOT_YET_VALID" in _codes(old_data, pol, evaluation_date=date(2026, 11, 30))
    assert "SCHEME_EXPIRED" in _codes(old_data, pol, evaluation_date=date(2027, 6, 1))


def test_eligible_states_ignore_case():
    pol = SchemePolicy.from_config("RESCHEDULING", {"eligible_states": ["MAHARASHTRA"]})
    ok = run_scenario(make_loan(state="Maharashtra"), pol, ProposalInput("ADDITIONAL_TENURE", additional_tenure=6))
    assert "STATE_NOT_ELIGIBLE" not in {v.code for v in ok["proposed"].violations}
    bad = run_scenario(make_loan(state="Goa"), pol, ProposalInput("ADDITIONAL_TENURE", additional_tenure=6))
    assert "STATE_NOT_ELIGIBLE" in {v.code for v in bad["proposed"].violations}


def test_min_pos_includes_overdue_principal_and_min_emis_pending():
    pol = SchemePolicy.from_config("RESCHEDULING", {"min_pos": "50000", "min_emis_pending": 12})
    p = ProposalInput("ADDITIONAL_TENURE", additional_tenure=6)
    codes = lambda loan: {v.code for v in run_scenario(loan, pol, p)["proposed"].violations}  # noqa: E731
    # 45,000 future principal + 8,000 overdue principal = 53,000: meets the minimum
    assert "POS_BELOW_MIN" not in codes(make_loan(principal_outstanding="45000", overdues={"OVERDUE_PRINCIPAL": "8000"}))
    assert "POS_BELOW_MIN" in codes(make_loan(principal_outstanding="45000", overdues={"OVERDUE_PRINCIPAL": "4000"}))
    assert "EMIS_PENDING_BELOW_MIN" in codes(make_loan(principal_outstanding="60000", remaining_instalments=11))
    assert "EMIS_PENDING_BELOW_MIN" not in codes(make_loan(principal_outstanding="60000", remaining_instalments=12))


def test_eligible_branches():
    pol = SchemePolicy.from_config("RESCHEDULING", {"eligible_branches": ["PUN01", "NSK02"]})
    p = ProposalInput("ADDITIONAL_TENURE", additional_tenure=6)
    ok = run_scenario(make_loan(branch_code="pun01"), pol, p)      # codes compared case-insensitively
    assert "BRANCH_NOT_ELIGIBLE" not in {v.code for v in ok["proposed"].violations}
    bad = run_scenario(make_loan(branch_code="IND01"), pol, p)
    assert "BRANCH_NOT_ELIGIBLE" in {v.code for v in bad["proposed"].violations}
    anyb = run_scenario(make_loan(branch_code="IND01"), SchemePolicy.from_config("RESCHEDULING", {}), p)
    assert "BRANCH_NOT_ELIGIBLE" not in {v.code for v in anyb["proposed"].violations}


def test_scheme_type_mismatch_and_bad_config():
    with pytest.raises(EngineError):
        SchemePolicy.from_config("RESTRUCTURING", {"eligible_components": ["MADE_UP"]})
    with pytest.raises(EngineError):
        SchemePolicy.from_config("RESTRUCTURING", {"interest_rate_mode": "FIXED"})


def test_invalid_loan_data_is_rejected():
    with pytest.raises(EngineError):
        make_loan(principal_outstanding=Decimal("0"))
    with pytest.raises(EngineError):
        make_loan(overdues={"OVERDUE_PRINCIPAL": Decimal("-5")})
    with pytest.raises(EngineError):
        make_loan(remaining_instalments=0)
    with pytest.raises(EngineError):
        ProposalInput("PROPOSED_EMI")


def test_actual_schedule_used_when_provided():
    rows = [{"instalment_no": i, "due_date": f"2027-{i:02d}-05", "emi": "10000",
             "principal_component": "9000", "interest_component": "1000"} for i in range(1, 3)]
    rows[0]["opening_principal"] = "18000"
    loan = make_loan(principal_outstanding=Decimal("18000"), remaining_instalments=2, actual_schedule=rows)
    ex = build_existing(loan)
    assert ex.schedule.basis == "ACTUAL_UPLOADED"
    assert ex.total_future_interest == Decimal("2000.00")


def test_results_are_reproducible():
    a = serialise(run_scenario(make_loan(), RESTRUCTURE, ProposalInput("ADDITIONAL_TENURE", additional_tenure=12)))
    b = serialise(run_scenario(make_loan(), RESTRUCTURE, ProposalInput("ADDITIONAL_TENURE", additional_tenure=12)))
    assert a == b


def test_format_inr():
    assert format_inr(Decimal("235000")) == "₹2,35,000"
    assert format_inr(Decimal("12500")) == "₹12,500"
    assert format_inr(Decimal("10000000")) == "₹1,00,00,000"
    assert format_inr(Decimal("999")) == "₹999"
    assert format_inr(Decimal("-3500")) == "-₹3,500"
