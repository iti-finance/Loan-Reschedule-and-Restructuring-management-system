"""Administrator bulk "review, verify and approve" on the Proposals list."""
from decimal import Decimal

API = "/api/v1"


def _submitted(client, maker, admin, months):
    loan_id = client.get(f"{API}/loans", params={"search": "VFL2400001"}, headers=maker).json()["items"][0]["id"]
    v = {x["scheme_type"]: x["id"] for x in client.get(f"{API}/schemes/active-versions", headers=admin).json()}
    r = client.post(f"{API}/simulations", headers=maker, json={
        "loan_account_id": loan_id, "scheme_version_id": v["RESCHEDULING"],
        "params": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": months}})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    assert client.post(f"{API}/simulations/{sid}/workflow", headers=maker, json={"action": "SUBMIT"}).status_code == 200
    return sid


def test_admin_bulk_approves_and_skips_what_the_rules_refuse(client, maker, checker, approver, admin):
    plain = _submitted(client, maker, admin, 6)              # SUBMITTED: review + verify + approve
    verified = _submitted(client, maker, admin, 7)           # verified by the checker: approve only
    wf = lambda sid, h, a: client.post(f"{API}/simulations/{sid}/workflow", headers=h, json={"action": a})
    assert wf(verified, checker, "START_REVIEW").status_code == 200
    assert wf(verified, checker, "VERIFY").status_code == 200
    in_review = _submitted(client, maker, admin, 8)          # another checker's review in progress: skipped
    assert wf(in_review, checker, "START_REVIEW").status_code == 200
    draft = client.post(f"{API}/simulations", headers=maker, json={
        "loan_account_id": client.get(f"{API}/simulations/{plain}", headers=admin).json()["loan_account_id"],
        "scheme_version_id": client.get(f"{API}/simulations/{plain}", headers=admin).json()["scheme_version_id"],
        "params": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 9}}).json()["id"]   # DRAFT: skipped

    body = {"ids": [plain, verified, in_review, draft, 99999999], "remarks": "Year-end relief drive"}
    assert client.post(f"{API}/simulations/bulk-approve", headers=approver, json=body).status_code == 403
    assert client.post(f"{API}/simulations/bulk-approve", headers=checker, json=body).status_code == 403

    # "Select all": every SUBMITTED / UNDER_REVIEW proposal matching the filters, across pages.
    sel = client.get(f"{API}/simulations", headers=admin, params={"approvable_ids": True, "page_size": 1}).json()
    assert {plain, verified, in_review} <= set(sel["ids"]) and draft not in sel["ids"]
    assert sel["total"] == len(sel["ids"]) and sel["limit"] >= 1
    only_review = client.get(f"{API}/simulations", headers=admin,
                             params={"approvable_ids": True, "status": "UNDER_REVIEW"}).json()["ids"]
    assert {verified, in_review} <= set(only_review) and plain not in only_review

    # The KPI preview predicts exactly what the approval will do, and adds up the proposals' own figures.
    assert client.post(f"{API}/simulations/selection-summary", headers=approver, json={"ids": body["ids"]}).status_code == 403
    kpi = client.post(f"{API}/simulations/selection-summary", headers=admin, json={"ids": body["ids"]})
    assert kpi.status_code == 200, kpi.text
    kpi = kpi.json()
    assert kpi["count"] == 4 and kpi["not_found"] == 1 and kpi["will_approve"] == 2
    assert {s["key"]: s["count"] for s in kpi["skipped"]} == {"STATUS": 1, "OTHER_CHECKER": 1}
    rows = [client.get(f"{API}/simulations/{sid}", headers=admin).json() for sid in (plain, verified, in_review, draft)]
    assert Decimal(kpi["emi_existing"]) == sum(Decimal(x["existing_emi"]) for x in rows)
    assert Decimal(kpi["additional_interest"]) == sum(Decimal(x["additional_interest"]) for x in rows)
    assert kpi["max_tenure"] == max(x["proposed_tenure"] for x in rows)
    assert kpi["max_extension"] == max(x["proposed_tenure"] - x["existing_tenure"] for x in rows) == 9
    assert kpi["rescheduling"] == 4 and kpi["restructuring"] == 0
    assert kpi["latest_maturity"] and kpi["maturity_pushed_later"] == 4
    assert kpi["latest_maturity_existing"] and kpi["latest_maturity_existing"] < kpi["latest_maturity"]
    assert kpi["in_relief"] == 0 and kpi["max_relief_months"] == 0     # tenure extensions only: no relief period

    r = client.post(f"{API}/simulations/bulk-approve", headers=admin, json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    ref = lambda sid: client.get(f"{API}/simulations/{sid}", headers=admin).json()["simulation_ref"]
    assert out["approved"] == [ref(plain), ref(verified)]
    reasons = {s["simulation_ref"]: s["reason"] for s in out["skipped"]}
    assert "assigned checker" in reasons[ref(in_review)]
    assert "DRAFT" in reasons[ref(draft)]
    assert "99999999" in reasons

    status = lambda sid: client.get(f"{API}/simulations/{sid}", headers=admin).json()["status"]
    assert status(plain) == status(verified) == "APPROVED"
    assert status(in_review) == "UNDER_REVIEW" and status(draft) == "DRAFT"   # skipped ones untouched

    logs = client.get(f"{API}/audit-logs", params={"entity_type": "simulation", "entity_id": str(plain)},
                      headers=admin).json()["items"]
    steps = {x["action"]: x["new"] for x in logs if x["action"].startswith("WORKFLOW_")}
    assert {"WORKFLOW_VERIFY", "WORKFLOW_APPROVE"} <= set(steps) and "WORKFLOW_START_REVIEW" not in steps
    assert steps["WORKFLOW_APPROVE"]["remarks"] == "Year-end relief drive"


def test_bulk_approve_needs_at_least_one_id(client, admin):
    assert client.post(f"{API}/simulations/bulk-approve", headers=admin, json={"ids": []}).status_code == 422
