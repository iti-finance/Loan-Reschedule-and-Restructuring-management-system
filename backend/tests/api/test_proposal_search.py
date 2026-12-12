"""Proposals & approvals list: search by (part of) the loan account number, plus CORS_ORIGINS formats."""
import pytest

from app.core.config import Settings
from tests.api.test_loan_delete import _sim

API = "/api/v1"


def _refs(client, headers, **params):
    r = client.get(f"{API}/simulations", headers=headers, params={"page_size": 200, **params})
    assert r.status_code == 200, r.text
    return {s["loan_account_number"] for s in r.json()["items"]}, r.json()["total"]


def test_search_by_loan_number(client, maker, new_loan):
    a = new_loan(maker, loan_account_number="SRCH-LVGON17525")
    b = new_loan(maker, loan_account_number="SRCH-OTHER99")
    _sim(client, maker, a)
    _sim(client, maker, b)

    found, total = _refs(client, maker, loan_number="lvgon17525")        # partial, any case
    assert found == {"SRCH-LVGON17525"} and total == 1
    found, _ = _refs(client, maker, loan_number="  SRCH-  ")              # trimmed; matches both
    assert {"SRCH-LVGON17525", "SRCH-OTHER99"} <= found
    assert _refs(client, maker, loan_number="NO-SUCH-LOAN")[1] == 0
    assert _refs(client, maker, loan_number="%")[1] == 0                   # wildcards are literal
    # combines with the queue and the bulk "select all" ids
    assert _refs(client, maker, loan_number="LVGON17525", mine="true")[1] == 1
    r = client.get(f"{API}/simulations", headers=maker, params={"loan_number": "OTHER99", "actionable": "COMMUNICATE"})
    assert r.status_code == 200 and r.json()["total"] == 0


def test_search_respects_branch_scope(client, maker, maker2, new_loan):
    loan = new_loan(maker, loan_account_number="SRCH-PUNEONLY1")            # PUN01: maker1's branch
    _sim(client, maker, loan)
    assert _refs(client, maker, loan_number="PUNEONLY1")[1] == 1
    assert _refs(client, maker2, loan_number="PUNEONLY1")[1] == 0          # maker2 (Indore) cannot see it


@pytest.mark.parametrize("value, expected", [
    ("http://a", ["http://a"]),
    ("http://a, http://b", ["http://a", "http://b"]),
    ('["http://a","http://b"]', ["http://a", "http://b"]),
])
def test_cors_origins_formats(monkeypatch, value, expected):
    monkeypatch.setenv("CORS_ORIGINS", value)
    assert Settings(_env_file=None).CORS_ORIGINS == expected
