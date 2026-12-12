"""Unit tests for core amortisation maths. Pure engine; no database or web stack."""
from datetime import date
from decimal import Decimal

import pytest

from app.engine.core import (
    calculate_emi,
    calculate_emi_exact,
    calculate_tenure,
    generate_schedule,
    instalments_until,
    part_payment_adjustment,
    schedule_from_actual,
)
from app.engine.decimal_utils import add_months, round_to
from app.engine.types import DayCount, EngineError, Frequency, RoundingMode, RoundingRule

PAISE = RoundingRule(emi_unit=Decimal("0.01"))


# ----------------------------------------------------------------- EMI

def test_emi_textbook_value():
    # 1,00,000 @ 12% p.a. for 12 months -> 8,884.88 (standard published value)
    assert calculate_emi(Decimal("100000"), Decimal("12"), 12, rounding=PAISE) == Decimal("8884.88")


def test_emi_second_known_value():
    # 1,00,000 @ 10% p.a. for 24 months -> 4,614.49
    assert calculate_emi(Decimal("100000"), Decimal("10"), 24, rounding=PAISE) == Decimal("4614.49")


def test_emi_rounded_to_rupee_by_default():
    assert calculate_emi(Decimal("100000"), Decimal("12"), 12) == Decimal("8885.00")


def test_emi_rounding_up_to_ten():
    rule = RoundingRule(emi_unit=Decimal("10"), emi_mode=RoundingMode.UP)
    assert calculate_emi(Decimal("100000"), Decimal("12"), 12, rounding=rule) == Decimal("8890.00")


def test_emi_zero_interest():
    assert calculate_emi(Decimal("120000"), Decimal("0"), 12) == Decimal("10000.00")


def test_emi_rejects_bad_inputs():
    with pytest.raises(EngineError):
        calculate_emi(Decimal("0"), Decimal("12"), 12)
    with pytest.raises(EngineError):
        calculate_emi(Decimal("100000"), Decimal("-1"), 12)
    with pytest.raises(EngineError):
        calculate_emi(Decimal("100000"), Decimal("12"), 0)
    with pytest.raises(EngineError):
        calculate_emi(None, Decimal("12"), 12)  # type: ignore[arg-type]


def test_emi_quarterly_frequency():
    emi = calculate_emi(Decimal("100000"), Decimal("12"), 4, Frequency.QUARTERLY, PAISE)
    # r = 3% per quarter -> 26,902.70
    assert emi == Decimal("26902.70")


# ----------------------------------------------------------------- tenure

def test_tenure_is_inverse_of_emi():
    exact = calculate_emi_exact(Decimal("250000"), Decimal("14"), 36)
    t = calculate_tenure(Decimal("250000"), Decimal("14"), exact)
    assert t.instalments == 36


def test_tenure_rounds_up_for_partial_last_instalment():
    t = calculate_tenure(Decimal("100000"), Decimal("12"), Decimal("8000"))
    assert t.instalments == 14
    assert Decimal("13") < t.exact < Decimal("14")


def test_tenure_emi_too_low_raises():
    with pytest.raises(EngineError) as e:
        calculate_tenure(Decimal("100000"), Decimal("12"), Decimal("1000"))  # interest alone is 1000
    assert e.value.code == "EMI_TOO_LOW"


def test_tenure_zero_interest():
    assert calculate_tenure(Decimal("100000"), Decimal("0"), Decimal("30000")).instalments == 4


def test_instalments_until_maturity():
    assert instalments_until(date(2026, 1, 5), date(2026, 12, 5)) == 12
    with pytest.raises(EngineError):
        instalments_until(date(2026, 1, 5), date(2025, 12, 5))


# ----------------------------------------------------------------- schedule

def test_schedule_closes_exactly_to_zero_and_reconciles():
    s = generate_schedule(Decimal("100000"), Decimal("12"), 12, date(2026, 1, 5))
    assert s.rows[-1].closing_principal == Decimal("0.00")
    assert s.summary.total_principal == Decimal("100000.00")
    assert s.summary.total_payment == s.summary.total_principal + s.summary.total_interest
    assert s.rows[-1].cumulative_interest == s.summary.total_interest
    for prev, row in zip(s.rows, s.rows[1:]):
        assert row.opening_principal == prev.closing_principal
    for row in s.rows:
        assert row.principal_component + row.interest_component == row.emi


def test_schedule_last_instalment_absorbs_rounding():
    s = generate_schedule(Decimal("100000"), Decimal("12"), 12, date(2026, 1, 5))
    assert s.summary.regular_emi == Decimal("8885.00")
    assert s.rows[-1].emi != Decimal("8885.00")  # adjusted final instalment
    assert abs(s.rows[-1].emi - Decimal("8885")) < Decimal("100")


def test_schedule_first_interest_is_one_period():
    s = generate_schedule(Decimal("100000"), Decimal("12"), 12, date(2026, 1, 5))
    assert s.rows[0].interest_component == Decimal("1000.00")


def test_schedule_zero_interest():
    s = generate_schedule(Decimal("120000"), Decimal("0"), 12, date(2026, 1, 5))
    assert s.summary.total_interest == Decimal("0.00")
    assert all(r.emi == Decimal("10000.00") for r in s.rows)


def test_schedule_month_end_anchor():
    s = generate_schedule(Decimal("30000"), Decimal("10"), 3, date(2026, 1, 31))
    assert [r.due_date for r in s.rows] == [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31)]


def test_add_months_leap_year():
    assert add_months(date(2028, 1, 31), 1) == date(2028, 2, 29)


def test_actual_365_irregular_first_instalment():
    # Interest starts 45 days before first due date -> larger first interest than a regular month
    s = generate_schedule(Decimal("100000"), Decimal("12"), 12, date(2026, 2, 15),
                          day_count=DayCount.ACTUAL_365, interest_start_date=date(2026, 1, 1))
    assert s.rows[0].days == 45
    assert s.rows[0].interest_component == Decimal("1479.45")  # 100000*12%*45/365
    assert s.rows[-1].closing_principal == Decimal("0.00")


def test_high_emi_closes_early_with_note():
    s = generate_schedule(Decimal("10000"), Decimal("12"), 12, date(2026, 1, 5), emi=Decimal("5000"))
    assert len(s.rows) == 3
    assert s.rows[-1].closing_principal == Decimal("0.00")
    assert any("closes at instalment" in n for n in s.notes)


def test_negative_amortisation_rejected():
    with pytest.raises(EngineError) as e:
        generate_schedule(Decimal("100000"), Decimal("12"), 24, date(2026, 1, 5), emi=Decimal("900"))
    assert e.value.code == "NEGATIVE_AMORTISATION"


def test_round_to_modes():
    assert round_to(Decimal("8884.50"), Decimal("1"), RoundingMode.HALF_UP) == Decimal("8885.00")
    assert round_to(Decimal("8884.01"), Decimal("1"), RoundingMode.UP) == Decimal("8885.00")
    assert round_to(Decimal("8884.99"), Decimal("1"), RoundingMode.DOWN) == Decimal("8884.00")


# ----------------------------------------------------------------- actual schedule

def test_actual_schedule_valid():
    rows = [
        {"instalment_no": 1, "due_date": "2026-01-05", "emi": "5000", "principal_component": "4000",
         "interest_component": "1000", "opening_principal": "8000"},
        {"instalment_no": 2, "due_date": "2026-02-05", "emi": "4040", "principal_component": "4000",
         "interest_component": "40"},
    ]
    s = schedule_from_actual(rows)
    assert s.basis == "ACTUAL_UPLOADED"
    assert s.summary.total_interest == Decimal("1040.00")
    assert s.notes == []


def test_actual_schedule_continuity_errors_are_reported_not_fixed():
    rows = [
        {"instalment_no": 1, "due_date": "2026-01-05", "emi": "5000", "principal_component": "3000",
         "interest_component": "1000", "opening_principal": "8000"},
        {"instalment_no": 2, "due_date": "2026-01-05", "emi": "4040", "principal_component": "4000",
         "interest_component": "40", "opening_principal": "7000"},
    ]
    s = schedule_from_actual(rows)
    joined = " ".join(s.notes)
    assert "differs from EMI" in joined
    assert "does not match previous closing" in joined
    assert "not after previous due date" in joined
    assert "does not close to zero" in joined


# ----------------------------------------------------------------- part payment

def test_part_payment_reduce_emi_and_tenure():
    r1 = part_payment_adjustment(Decimal("100000"), Decimal("20000"), Decimal("12"), Decimal("8885"), 12, "REDUCE_EMI")
    assert r1.revised_principal == Decimal("80000.00")
    assert r1.revised_emi == calculate_emi(Decimal("80000"), Decimal("12"), 12)
    r2 = part_payment_adjustment(Decimal("100000"), Decimal("20000"), Decimal("12"), Decimal("8885"), 12, "REDUCE_TENURE")
    assert r2.revised_instalments < 12
    with pytest.raises(EngineError):
        part_payment_adjustment(Decimal("100000"), Decimal("200000"), Decimal("12"), Decimal("8885"), 12, "REDUCE_EMI")
