"""Bulk (multi-loan) simulation: criteria, scheme modes, saving as proposals, bulk submit, saved criteria."""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models import SchemeVersion, User
from app.schemas import BatchParams
from app.services.batch_simulations import resolve_params
from app.services.loans import upsert_loan
from scripts.seed import build_loan

API = "/api/v1"
TAG = "BULKTEST"   # manufacturer on the loans made here, so criteria select only them

# (lan, cust, name, mobile, branch, product, reg, dealer, amount, rate, tenure, disbursed, due day, missed, penal, bounce)
ROWS = [
    ("BLK0000001", "CBLK01", "Bulk One", "9800000001", "PUN01", "CV", "MH12BK0001", "D", 800000, "14.00", 48, date(2024, 5, 10), 5, 2, "500", "590"),
    ("BLK0000002", "CBLK02", "Bulk Two", "9800000002", "PUN01", "PV", "MH12BK0002", "D", 500000, "12.00", 60, date(2024, 7, 10), 5, 0, "0", "0"),
    ("BLK0000003", "CBLK03", "Bulk Three", "9800000003", "PUN01", "TW", "MH12BK0003", "D", 120000, "18.00", 36, date(2025, 3, 10), 5, 1, "200", "0"),
    ("BLK0000004", "CBLK04", "Bulk Four", "9800000004", "IND01", "CV", "MP09BK0004", "D", 900000, "15.00", 48, date(2024, 4, 10), 10, 3, "900", "1180"),
]


@pytest.fixture(scope="module")
def bulk_loans():
    db = SessionLocal()
    try:
        admin = db.scalar(select(User).where(User.username == "admin"))
        ids = {}
        for row in ROWS:
            data, _ = build_loan(row)
            loan, _, _ = upsert_loan(db, data.model_copy(update={"manufacturer": TAG}), admin, "MANUAL")
            ids[row[0]] = loan.id
        db.commit()
        return ids
    finally:
        db.close()


@pytest.fixture(scope="module")
def versions():
    db = SessionLocal()
    try:
        # other test modules add and retire scheme versions: use the active sample ones
        out = {}
        for v in db.scalars(select(SchemeVersion).order_by(SchemeVersion.id)).all():
            if v.status == "ACTIVE" and v.scheme.is_active and v.scheme.code in ("RESCH_SAMPLE", "RESTR_SAMPLE"):
                out[v.scheme.scheme_type] = v.id
        assert set(out) == {"RESCHEDULING", "RESTRUCTURING"}, out
        return out
    finally:
        db.close()


def _run(client, headers, body):
    r = client.post(f"{API}/simulation-batches", json=body, headers=headers)
    assert r.status_code == 202, r.text
    b = client.get(f"{API}/simulation-batches/{r.json()['id']}", headers=headers).json()  # background task has run
    assert b["status"] == "COMPLETED", b
    return b


def _items(client, headers, bid, **params):
    r = client.get(f"{API}/simulation-batches/{bid}/items", params={"page_size": 500, **params}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["items"]


def test_match_counts_and_branch_scope(client, admin, maker, bulk_loans):
    crit = {"manufacturers": [TAG]}
    a = client.post(f"{API}/simulation-batches/match", json=crit, headers=admin).json()
    assert a["count"] == 4
    assert Decimal(a["total_pos"]) > 0 and sum(a["dpd_mix"].values()) == 4
    m = client.post(f"{API}/simulation-batches/match", json=crit, headers=maker).json()
    assert m["count"] == 3                       # maker1 sees only Pune Main
    assert {x["branch"] for x in m["sample"]} == {"Pune Main"}
    hi = client.post(f"{API}/simulation-batches/match", json={**crit, "dpd_min": 1}, headers=admin).json()
    assert hi["count"] == 3                      # BLK0000002 has no missed EMI
    pos = client.post(f"{API}/simulation-batches/match", json={**crit, "pos_max": 200000}, headers=admin).json()
    assert [x["loan_account_number"] for x in pos["sample"]] == ["BLK0000003"]


def test_criteria_validation(client, admin, versions):
    r = client.post(f"{API}/simulation-batches/match", json={"dpd_min": 30, "dpd_max": 10}, headers=admin)
    assert r.status_code == 422
    body = {"criteria": {"manufacturers": [TAG]}, "scheme_mode": "SINGLE",
            "scheme_version_ids": [versions["RESCHEDULING"], versions["RESTRUCTURING"]],
            "params": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 6}}
    assert client.post(f"{API}/simulation-batches", json=body, headers=admin).status_code == 422
    body.update(scheme_mode="SINGLE", scheme_version_ids=[versions["RESCHEDULING"]], params={"tenure_mode": "PROPOSED_EMI"})
    assert client.post(f"{API}/simulation-batches", json=body, headers=admin).status_code == 422
    body.update(params={"tenure_mode": "KEEP_TENURE"}, criteria={"loan_numbers": ["NO-SUCH-LOAN"]})
    assert client.post(f"{API}/simulation-batches", json=body, headers=admin).json()["error"]["code"] == "NO_LOANS"


def test_permission_required(client, checker):
    assert client.post(f"{API}/simulation-batches/match", json={}, headers=checker).status_code == 403


def test_single_scheme_batch(client, admin, bulk_loans, versions):
    b = _run(client, admin, {"name": "Pune + Indore test", "criteria": {"manufacturers": [TAG]}, "scheme_mode": "SINGLE",
                             "scheme_version_ids": [versions["RESCHEDULING"]],
                             "params": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 12}})
    assert b["total_loans"] == 4 and b["processed_loans"] == 4 and b["eligible_count"] == 4
    items = _items(client, admin, b["id"])
    assert len(items) == 4 and all(i["outcome"] == "ELIGIBLE" for i in items)
    assert all(i["proposed_tenure"] == i["existing_tenure"] + 12 for i in items)
    assert all(Decimal(i["proposed_emi"]) < Decimal(i["existing_emi"]) for i in items)
    s = client.get(f"{API}/simulation-batches/{b['id']}/summary", headers=admin).json()
    assert s["eligible_loans"] == 4 and s["per_scheme"][0]["eligible"] == 4
    one = client.get(f"{API}/simulation-batches/{b['id']}/items/{items[0]['id']}", headers=admin).json()
    assert one["proposed"]["schedule"] and one["comparison"]["metrics"]
    x = client.get(f"{API}/simulation-batches/{b['id']}/export.xlsx", headers=admin)
    assert x.status_code == 200 and x.content[:2] == b"PK"


def test_ineligible_reason_recorded(client, admin, bulk_loans, versions):
    # sample rescheduling scheme allows at most 24 additional months
    b = _run(client, admin, {"criteria": {"manufacturers": [TAG]}, "scheme_mode": "SINGLE",
                             "scheme_version_ids": [versions["RESCHEDULING"]],
                             "params": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 30}})
    assert b["ineligible_count"] == 4 and b["eligible_count"] == 0
    items = _items(client, admin, b["id"], reason="TENURE_ABOVE_MAX")
    assert len(items) == 4
    s = client.get(f"{API}/simulation-batches/{b['id']}/summary", headers=admin).json()
    top = s["top_reasons"][0]
    assert top["code"] == "TENURE_ABOVE_MAX" and top["outcome"] == "INELIGIBLE"
    assert top["title"] == "Additional tenure above the scheme maximum" and "30" in top["example"]
    assert s["drafts"] == 0


def test_auto_pick_takes_first_eligible_scheme(client, admin, bulk_loans, versions):
    b = _run(client, admin, {"criteria": {"manufacturers": [TAG]}, "scheme_mode": "AUTO",
                             "scheme_version_ids": [versions["RESCHEDULING"], versions["RESTRUCTURING"]],
                             "params": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 30}})
    items = _items(client, admin, b["id"])
    assert len(items) == 4                      # one result per loan
    assert {i["scheme_type"] for i in items} == {"RESTRUCTURING"}   # rescheduling refused 30 months
    assert all(any(r["code"] == "TENURE_ABOVE_MAX" for r in i["reasons"]) for i in items)


def test_compare_mode_one_row_per_scheme(client, admin, bulk_loans, versions):
    b = _run(client, admin, {"criteria": {"manufacturers": [TAG]}, "scheme_mode": "COMPARE",
                             "scheme_version_ids": [versions["RESCHEDULING"], versions["RESTRUCTURING"]],
                             "params": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 6}})
    items = _items(client, admin, b["id"])
    assert len(items) == 8 and b["eligible_count"] == 4
    s = client.get(f"{API}/simulation-batches/{b['id']}/summary", headers=admin).json()
    assert len(s["per_scheme"]) == 2


def _check_schedule_report(client, headers, b, sims):
    """Reports & MIS: the saved proposals' repayment schedules, filtered to one bulk run."""
    runs = client.get(f"{API}/reports/bulk-runs", headers=headers).json()
    assert any(r["id"] == b["id"] and r["proposals"] == 3 for r in runs)
    url = f"{API}/reports/REPAYMENT_SCHEDULES"
    proposed = client.get(url, params={"batch_id": b["id"], "page_size": 500}, headers=headers).json()
    detail = [client.get(f"{API}/simulations/{s['id']}", headers=headers).json() for s in sims]
    assert proposed["total"] == sum(len(d["proposed_schedule"]) for d in detail)
    rows = proposed["rows"]
    assert {r["schedule"] for r in rows} == {"Proposed"} and {r["batch_ref"] for r in rows} == {b["batch_ref"]}
    assert {r["simulation_ref"] for r in rows} == {s["simulation_ref"] for s in sims}
    first = [r for r in rows if r["simulation_ref"] == rows[0]["simulation_ref"]]
    assert [r["instalment_no"] for r in first] == sorted(r["instalment_no"] for r in first)
    both = client.get(url, params={"batch_id": b["id"], "include_existing": "true", "page_size": 1}, headers=headers).json()
    assert both["total"] == proposed["total"] + sum(len(d["existing_schedule"]) for d in detail)
    x = client.get(f"{url}/export", params={"batch_id": b["id"], "fmt": "xlsx"}, headers=headers)
    assert x.status_code == 200 and x.content.startswith(b"PK")
    assert client.get(f"{url}/export", params={"batch_id": b["id"], "fmt": "pdf"}, headers=headers).status_code == 422


def test_save_as_proposals_and_bulk_submit(client, maker, maker2, checker, bulk_loans, versions):
    b = _run(client, maker, {"criteria": {"manufacturers": [TAG]}, "scheme_mode": "SINGLE",
                             "scheme_version_ids": [versions["RESCHEDULING"]],
                             "params": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 12}})
    assert b["total_loans"] == 3                 # maker1: own branch only
    # another branch's maker cannot open it
    assert client.get(f"{API}/simulation-batches/{b['id']}", headers=maker2).status_code == 404
    r = client.post(f"{API}/simulation-batches/{b['id']}/promote", json={"all_eligible": True}, headers=maker)
    assert r.status_code == 200, r.text
    out = r.json()
    assert len(out["created"]) == 3 and out["remaining"] == 0
    sims = client.get(f"{API}/simulations", params={"batch_id": b["id"]}, headers=maker).json()
    assert sims["total"] == 3 and {s["status"] for s in sims["items"]} == {"DRAFT"}
    assert client.get(f"{API}/simulation-batches/{b['id']}/summary", headers=maker).json()["drafts"] == 3
    _check_schedule_report(client, checker, b, sims["items"])
    branch = _items(client, maker, b["id"])[0]["branch"]
    assert len(_items(client, maker, b["id"], branch=branch)) == 3
    assert _items(client, maker, b["id"], branch="NO SUCH BRANCH") == []
    again = client.post(f"{API}/simulation-batches/{b['id']}/promote", json={"all_eligible": True}, headers=maker).json()
    assert again["created"] == []
    sub = client.post(f"{API}/simulation-batches/{b['id']}/submit", json={"all_eligible": True}, headers=maker).json()
    assert len(sub["submitted"]) == 3 and sub["skipped"] == []
    sims = client.get(f"{API}/simulations", params={"batch_id": b["id"]}, headers=maker).json()
    assert {s["status"] for s in sims["items"]} == {"SUBMITTED"}
    assert client.get(f"{API}/simulation-batches/{b['id']}/summary", headers=maker).json()["drafts"] == 0
    # those loans now have proposals in progress, so a new batch leaves them out by default
    m = client.post(f"{API}/simulation-batches/match", json={"manufacturers": [TAG]}, headers=maker).json()
    assert m["count"] == 0
    # ...and a batch that includes them anyway cannot save a second proposal
    b2 = _run(client, maker, {"criteria": {"manufacturers": [TAG], "exclude_in_progress": False}, "scheme_mode": "SINGLE",
                              "scheme_version_ids": [versions["RESCHEDULING"]],
                              "params": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 6}})
    p2 = client.post(f"{API}/simulation-batches/{b2['id']}/promote", json={"all_eligible": True}, headers=maker).json()
    assert p2["created"] == [] and len(p2["skipped"]) == 3
    assert all("already in progress" in s["reason"] for s in p2["skipped"])


def test_presets_shared_across_organisation(client, maker, maker2, admin):
    body = {"name": "Pune 90+ DPD", "description": "test", "criteria": {"dpd_buckets": ["90+"], "pos_min": "100000"}}
    r = client.post(f"{API}/simulation-criteria-presets", json=body, headers=maker)
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    assert client.post(f"{API}/simulation-criteria-presets", json=body, headers=maker2).status_code == 409
    seen = client.get(f"{API}/simulation-criteria-presets", headers=maker2).json()
    p = next(x for x in seen if x["id"] == pid)
    assert p["criteria"]["dpd_buckets"] == ["90+"] and p["can_edit"] is False
    assert client.put(f"{API}/simulation-criteria-presets/{pid}", json=body, headers=maker2).status_code == 403
    body["name"] = "Pune 90+ DPD (renamed)"
    assert client.put(f"{API}/simulation-criteria-presets/{pid}", json=body, headers=maker).status_code == 200
    assert client.delete(f"{API}/simulation-criteria-presets/{pid}", headers=admin).status_code == 204
    assert all(x["id"] != pid for x in client.get(f"{API}/simulation-criteria-presets", headers=maker).json())


def test_filter_options(client, admin, bulk_loans):
    opts = client.get(f"{API}/simulation-batches/filter-options", headers=admin).json()
    assert TAG in opts["manufacturers"]


# ---------------------------------------------------------------- parameter resolver (no database)

class _Loan:
    emi_amount = Decimal("10450.40")
    maturity_date = date(2028, 6, 5)


def test_resolve_percentages_and_dates():
    p = resolve_params(BatchParams(tenure_mode="PROPOSED_EMI", proposed_emi_pct=Decimal("75")), _Loan())
    assert p.proposed_emi == Decimal("7838")
    p = resolve_params(BatchParams(tenure_mode="REDUCED_EMI_PERIOD", reduced_emi_pct=Decimal("50"),
                                   reduced_emi_months=6), _Loan())
    assert p.reduced_emi == Decimal("5225") and p.reduced_emi_months == 6 and p.moratorium_months is None
    p = resolve_params(BatchParams(tenure_mode="REDUCED_EMI_PERIOD", reduced_emi_pct=Decimal("50"),
                                   reduced_emi_months=6, moratorium_months=2), _Loan())
    assert p.moratorium_months == 2 and p.reduced_emi == Decimal("5225") and p.emi_after_basis == "CONTRACTUAL"
    p = resolve_params(BatchParams(tenure_mode="REDUCED_EMI_PERIOD", reduced_emi_pct=Decimal("50"), reduced_emi_months=6,
                                   emi_after_basis="CUSTOM", proposed_emi_pct=Decimal("110")), _Loan())
    assert p.emi_after_basis == "CUSTOM" and p.proposed_emi == Decimal("11495")
    p = resolve_params(BatchParams(tenure_mode="REDUCED_EMI_PERIOD", reduced_emi_pct=Decimal("50"), reduced_emi_months=6,
                                   emi_after_basis="RECALCULATED", additional_tenure=3), _Loan())
    assert p.emi_after_basis == "RECALCULATED" and p.additional_tenure == 3
    with pytest.raises(ValueError):   # CUSTOM needs the percentage
        BatchParams(tenure_mode="REDUCED_EMI_PERIOD", reduced_emi_pct=Decimal("50"), reduced_emi_months=6,
                    emi_after_basis="CUSTOM")
    p = resolve_params(BatchParams(tenure_mode="MATURITY_DATE", maturity_extension_months=9), _Loan())
    assert p.proposed_maturity_date == date(2029, 3, 5)
    p = resolve_params(BatchParams(tenure_mode="MORATORIUM", moratorium_months=3, moratorium_emi_basis="CUSTOM",
                                   proposed_emi_pct=Decimal("110")), _Loan())
    assert p.moratorium_months == 3 and p.proposed_emi == Decimal("11495")
