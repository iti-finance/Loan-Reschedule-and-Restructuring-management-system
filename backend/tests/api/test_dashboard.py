"""Dashboard: KPIs with previous period, pipeline, action centre, breakdowns, filters and branch scope.

Every request filters on a loan created here, so counts do not depend on what other tests created."""
from datetime import date, datetime, timedelta, timezone

from app.core.database import SessionLocal
from app.models import ApprovalWorkflow, LoanAccount, Simulation

API = "/api/v1"
LAN = "DASH00001"


def _create_loan(client, maker) -> int:
    r = client.post(f"{API}/loans", headers=maker, json={
        "customer_id": "CUSTDASH1", "customer_name": "Dashboard Borrower", "mobile_number": "9876500011",
        "loan_account_number": LAN, "branch_code": "PUN01", "product_code": "CV",
        "disbursement_date": "2025-01-10", "original_loan_amount": "300000", "original_tenure": 36,
        "interest_rate": "14", "emi_amount": "10254", "first_emi_date": "2025-02-05", "next_due_date": "2027-01-05",
        "maturity_date": "2028-01-05", "principal_outstanding": "130000", "current_dpd": 0, "emis_paid": 23,
        "emis_pending": 13, "data_as_of_date": "2026-12-01",
        "overdue": {"overdue_principal": "0", "overdue_interest": "0", "penal_interest": "0",
                    "bounce_charges": "0", "other_charges": "0"}})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _proposal(client, admin, loan_id, scheme_type, *actions) -> int:
    v = {x["scheme_type"]: x["id"] for x in client.get(f"{API}/schemes/active-versions", headers=admin).json()}
    r = client.post(f"{API}/simulations", headers=admin, json={
        "loan_account_id": loan_id, "scheme_version_id": v[scheme_type],
        "params": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 6}})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    for a in actions:
        extra = {"REJECT": {"remarks": "no"}, "APPROVE": {"remarks": "ok"},
                 "IMPLEMENT": {"implementation_reference": "LMS-DASH"}}.get(a, {})
        if a == "IMPLEMENT":
            assert client.post(f"{API}/simulations/{sid}/signed-acceptances", headers=admin,
                               files={"file": ("s.pdf", b"%PDF-1.4 signed")}).status_code == 201
        r = client.post(f"{API}/simulations/{sid}/workflow", headers=admin, json={"action": a, **extra})
        assert r.status_code == 200, (a, r.text)
    return sid


def test_dashboard(client, maker, maker2, checker, approver, admin, new_loan):
    loan_id = _create_loan(client, maker)
    review = ("SUBMIT", "START_REVIEW", "VERIFY")
    draft = _proposal(client, admin, loan_id, "RESCHEDULING")
    stale = _proposal(client, admin, loan_id, "RESTRUCTURING", "SUBMIT")
    _proposal(client, admin, loan_id, "RESCHEDULING", *review, "APPROVE", "COMMUNICATE")
    _proposal(client, admin, loan_id, "RESTRUCTURING", *review, "REJECT")
    # last: once relief is implemented, no further proposal can be made on the loan
    _proposal(client, admin, loan_id, "RESTRUCTURING", *review, "APPROVE", "COMMUNICATE", "IMPLEMENT")
    with SessionLocal() as db:
        db.query(ApprovalWorkflow).filter_by(simulation_id=stale).one().submitted_at = \
            datetime.now(timezone.utc) - timedelta(days=10)
        db.get(Simulation, draft).has_blocking_violations = True
        db.commit()

    get = lambda h=admin, **p: client.get(f"{API}/dashboard", params={"loan_account_number": LAN, **p}, headers=h)
    r = get()
    assert r.status_code == 200, r.text
    d = r.json()

    k = d["kpis"]["current"]
    assert (k["cases"], k["rescheduling"], k["restructuring"]) == (5, 2, 3)
    assert (k["pending"], k["approved"], k["rejected"], k["implemented"]) == (1, 2, 1, 1)
    assert k["approval_rate"] == 66.7 and k["avg_tat_days"] is not None and k["avg_tat_days"] >= 0
    assert d["kpis"]["previous"] is None and d["period"]["previous_from"] is None

    assert {s["status"]: s["count"] for s in d["pipeline"]["stages"]} == {
        "DRAFT": 1, "SUBMITTED": 1, "UNDER_REVIEW": 0, "APPROVED": 0, "COMMUNICATED": 1, "IMPLEMENTED": 1}
    assert d["pipeline"]["rejected"] == 1

    actions = lambda body: {a["key"]: a["count"] for a in body["actions"]}
    assert actions(d) == {"stale_approvals": 1, "awaiting_signed_copy": 1, "ready_to_implement": 1,
                          "lms_mismatch": 0, "drafts_with_violations": 1}

    assert [b["name"] for b in d["dpd_distribution"]] == ["0", "1-30", "31-60", "61-90", "90+"]
    assert d["dpd_distribution"][0]["cases"] == 5 and d["dpd_distribution"][-1]["cases"] == 0
    assert len(d["branches"]) == 1 and d["branches"][0]["cases"] == 5 and d["branches"][0]["approval_rate"] == 66.7
    assert len(d["states"]) == 1 and len(d["products"]) == 1
    assert isinstance(d["branches"][0]["id"], int) and isinstance(d["products"][0]["id"], int)
    assert "id" not in d["states"][0]
    pts = d["impact"]["points"]
    assert len(pts) == 5 and d["impact"]["limit"] == 500
    assert {p["scheme_type"] for p in pts} == {"RESCHEDULING", "RESTRUCTURING"}
    assert all(p["emi_reduction_pct"] > 0 and p["loan_account_number"] == LAN for p in pts)
    assert pts[0]["id"] > pts[-1]["id"]  # most recent first
    assert d["monthly_trend"][-1]["month"] == date.today().strftime("%Y-%m")
    assert d["monthly_trend"][-1]["cases"] == 5 and d["monthly_trend"][-1]["approved"] == 2
    # sparkline: 12 zero-filled months ending with the period's end, whatever the start date
    assert len(d["sparkline"]) == 12 and d["sparkline"][-1]["month"] == date.today().strftime("%Y-%m")
    assert d["sparkline"][-1]["cases"] == 5 and d["sparkline"][0]["cases"] == 0
    back = get(date_from="2025-01-01", date_to="2025-03-15").json()["sparkline"]
    assert [m["month"] for m in back][::11] == ["2024-04", "2025-03"]

    # previous period of equal length
    today = date.today()
    p = get(date_from=(today - timedelta(days=6)).isoformat(), date_to=today.isoformat()).json()
    assert p["kpis"]["current"]["cases"] == 5 and p["kpis"]["previous"]["cases"] == 0
    assert p["period"]["previous_to"] == (today - timedelta(days=7)).isoformat()
    assert p["period"]["previous_from"] == (today - timedelta(days=13)).isoformat()

    # date filters leave the action centre alone
    future = get(date_from="2099-01-01").json()
    assert future["kpis"]["current"]["cases"] == 0 and actions(future)["stale_approvals"] == 1
    assert get(date_from="2026-02-01", date_to="2026-01-01").status_code == 422
    assert get(scheme_type="RESCHEDULING").json()["kpis"]["current"]["cases"] == 2
    assert get(dpd_bucket="31-60").json()["kpis"]["current"]["cases"] == 0
    # list filters take several values, comma-separated: any of them matches
    assert get(scheme_type="RESCHEDULING,RESTRUCTURING").json()["kpis"]["current"]["cases"] == 5
    assert get(dpd_bucket="0,31-60").json()["kpis"]["current"]["cases"] == 5
    assert get(dpd_bucket="0,7-9").status_code == 422 and get(branch_id="1,x").status_code == 422

    # LMS data after implementation that disagrees with the approved maturity
    with SessionLocal() as db:
        loan = db.get(LoanAccount, loan_id)
        loan.data_as_of_date, loan.maturity_date = today + timedelta(days=1), date(2040, 1, 1)
        db.commit()
    assert actions(get().json())["lms_mismatch"] == 1

    # the proposal list drills into each action-centre count and agrees with it
    listed = lambda **p: {s["id"] for s in client.get(f"{API}/simulations", headers=admin,
                                                     params={"loan_account_id": loan_id, **p}).json()["items"]}
    assert listed(attention="stale_approvals") == {stale}
    assert listed(attention="drafts_with_violations") == {draft}
    assert len(listed(attention="awaiting_signed_copy")) == 1 and len(listed(attention="lms_mismatch")) == 1
    assert len(listed(attention="ready_to_implement")) == 1
    assert len(listed(date_from=today.isoformat(), scheme_type="RESTRUCTURING")) == 3
    assert len(listed(scheme_type="RESCHEDULING,RESTRUCTURING")) == 5
    assert listed(date_to="2000-01-01") == set() and listed(product_id=999999) == set()
    assert len(listed(state=d["states"][0]["name"])) == 5
    assert len(listed(dpd_bucket="0")) == 5 and listed(dpd_bucket="90+") == set()
    for bad in ({"attention": "bogus"}, {"dpd_bucket": "5-10"}):
        assert client.get(f"{API}/simulations", params=bad, headers=admin).status_code == 422

    # "your work": each role sees its own queues, and every count matches the list its link opens
    v = {x["scheme_type"]: x["id"] for x in client.get(f"{API}/schemes/active-versions", headers=maker).json()}
    other_loan = new_loan(maker)   # relief on loan_id is already implemented: no new proposal there
    sent_back = client.post(f"{API}/simulations", headers=maker, json={
        "loan_account_id": other_loan, "scheme_version_id": v["RESCHEDULING"],
        "params": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 6}}).json()["id"]
    wf = lambda h, a, **kw: client.post(f"{API}/simulations/{sent_back}/workflow", headers=h, json={"action": a, **kw})
    assert wf(maker, "SUBMIT").status_code == 200
    assert wf(checker, "START_REVIEW").status_code == 200
    assert wf(checker, "RETURN", remarks="Fix the tenure").status_code == 200

    def work(h):
        return {w["key"]: w for w in client.get(f"{API}/dashboard", headers=h).json()["my_work"]}

    def list_total(h, link):
        return client.get(f"{API}/simulations", headers=h, params={**link, "page_size": 200}).json()["total"]

    mine = work(maker)
    assert {"returned_to_me", "my_drafts", "my_to_communicate"} <= set(mine) and "to_approve" not in mine
    assert mine["returned_to_me"]["count"] >= 1
    assert {s["id"] for s in client.get(f"{API}/simulations", headers=admin, params={
        "loan_account_id": other_loan, "returned": "true", "status": "DRAFT"}).json()["items"]} == {sent_back}
    for h, keys in ((maker, ("returned_to_me", "my_drafts", "my_to_communicate")), (checker, ("to_check",)),
                    (approver, ("to_approve",))):
        items = work(h)
        for k in keys:
            assert items[k]["count"] == list_total(h, items[k]["link"]), (k, items[k])
    assert "to_check" not in work(approver) and "returned_to_me" not in work(checker)
    # overdue: the backdated submission has waited past the limit; drafts have no clock; just-returned is fresh
    assert work(checker)["to_check"]["overdue"] >= 1
    assert mine["my_drafts"]["overdue"] is None and mine["returned_to_me"]["overdue"] == 0

    # branch scope: maker1 is PUN01 and sees the loan, maker2 (IND01) does not
    assert get(maker).json()["kpis"]["current"]["cases"] == 5  # the returned one is on another loan
    assert get(maker2).json()["kpis"]["current"]["cases"] == 0
