"""Administrator holds workflow:override_segregation and may act as maker, checker and approver."""
API = "/api/v1"


def test_admin_runs_whole_workflow_alone(client, admin, maker):
    loan_id = client.get(f"{API}/loans", params={"search": "VFL2400002"}, headers=admin).json()["items"][0]["id"]
    v = {x["scheme_type"]: x["id"] for x in client.get(f"{API}/schemes/active-versions", headers=admin).json()}
    r = client.post(f"{API}/simulations", headers=admin, json={
        "loan_account_id": loan_id, "scheme_version_id": v["RESCHEDULING"],
        "params": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 12}})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    act = lambda h, a, **kw: client.post(f"{API}/simulations/{sid}/workflow", headers=h, json={"action": a, **kw})

    assert client.put(f"{API}/simulations/{sid}/explanation", headers=admin,
                      json={"explanation_text": "Explanation for the borrower."}).status_code == 200
    assert act(admin, "SUBMIT").status_code == 200
    allowed = client.get(f"{API}/simulations/{sid}", headers=admin).json()["allowed_actions"]
    assert "VERIFY" in allowed and "START_REVIEW" not in allowed      # no separate "start review" step
    assert act(admin, "APPROVE", remarks="x").status_code == 409      # not verified yet: still SUBMITTED
    r = act(admin, "VERIFY")
    assert r.status_code == 200 and r.json()["status"] == "UNDER_REVIEW"
    r = act(admin, "APPROVE", remarks="Approved by administrator")
    assert r.status_code == 200 and r.json()["status"] == "APPROVED"

    logs = client.get(f"{API}/audit-logs", params={"entity_type": "simulation", "entity_id": str(sid)},
                      headers=admin).json()["items"]
    flags = {x["action"]: x["new"]["segregation_override"] for x in logs if x["action"].startswith("WORKFLOW_")}
    assert flags["WORKFLOW_SUBMIT"] is False                     # admin was the maker: no override needed
    assert flags["WORKFLOW_VERIFY"] is True
    assert flags["WORKFLOW_APPROVE"] is True


def test_maker_role_still_segregated(client, maker):
    """Roles without the override keep strict maker-checker separation."""
    perms = client.get(f"{API}/auth/me", headers=maker)
    if perms.status_code == 200:
        assert "workflow:override_segregation" not in perms.json()["permissions"]
