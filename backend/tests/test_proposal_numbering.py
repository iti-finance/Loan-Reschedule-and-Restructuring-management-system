"""Proposal schedules continue the loan's existing instalment sequence."""
from app.services.documents import _continued_instalment_numbers


def test_infers_next_instalment_when_schedule_starts_at_one():
    rows = [{"instalment_no": 1}, {"instalment_no": 2}]
    loan = {"original_tenure": 36, "remaining_instalments": 28, "actual_schedule": None}
    assert [r["instalment_no"] for r in _continued_instalment_numbers(rows, loan)] == [9, 10]
    assert [r["instalment_no"] for r in rows] == [1, 2]


def test_preserves_uploaded_instalment_sequence():
    rows = [{"instalment_no": 9}, {"instalment_no": 10}]
    loan = {"original_tenure": 36, "remaining_instalments": 25,
            "actual_schedule": [{"instalment_no": 9}]}
    assert _continued_instalment_numbers(rows, loan) is rows


def test_uses_uploaded_start_when_proposed_rows_restart_at_one():
    rows = [{"instalment_no": 1}, {"instalment_no": 2}]
    loan = {"original_tenure": 36, "remaining_instalments": 25,
            "actual_schedule": [{"instalment_no": 9}]}
    assert [r["instalment_no"] for r in _continued_instalment_numbers(rows, loan)] == [9, 10]
