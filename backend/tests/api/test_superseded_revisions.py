"""Superseded revisions on the Proposals list, and the list's search by loan number, borrower or reference."""
from tests.api.test_bulk_post_approval import _approved

API = "/api/v1"


def _item(client, headers, sid, **params):
    r = client.get(f"{API}/simulations", headers=headers, params={"page_size": 200, **params})
    assert r.status_code == 200, r.text
    return next((s for s in r.json()["items"] if s["id"] == sid), None)


def _act(client, headers, sid, action, **extra):
    return client.post(f"{API}/simulations/{sid}/workflow", headers=headers, json={"action": action, **extra})


def test_approved_revision_supersedes_original(client, maker, admin, new_loan):
    loan = new_loan(maker)
    old = _approved(client, maker, admin, 6, loan)
    assert _act(client, maker, old, "COMMUNICATE").status_code == 200

    # A revision still in draft replaces nothing: the original can still go ahead.
    rev = client.post(f"{API}/simulations/{old}/revise", headers=maker,
                      json={"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 9})
    assert rev.status_code == 201, rev.text
    new, new_ref = rev.json()["id"], rev.json()["simulation_ref"]
    assert _item(client, admin, old)["superseded_by"] is None
    assert "IMPLEMENT" in client.get(f"{API}/simulations/{old}", headers=admin).json()["allowed_actions"]

    # Once the revision is approved, the original is superseded everywhere.
    assert _act(client, maker, new, "SUBMIT").status_code == 200
    assert client.post(f"{API}/simulations/bulk-approve", headers=admin, json={"ids": [new]}).json()["approved"]
    assert _item(client, admin, old)["superseded_by"] == new_ref
    assert _item(client, admin, new)["superseded_by"] is None
    detail = client.get(f"{API}/simulations/{old}", headers=admin).json()
    assert detail["superseded_by"] == new_ref and "IMPLEMENT" not in detail["allowed_actions"]

    r = _act(client, admin, old, "IMPLEMENT", implementation_reference="LMS-OLD")
    assert r.status_code == 409 and r.json()["error"]["code"] == "SUPERSEDED"
    out = client.post(f"{API}/simulations/bulk-workflow", headers=admin,
                      json={"action": "IMPLEMENT", "ids": [old], "implementation_reference": "LMS-OLD"}).json()
    assert out["done"] == [] and "Superseded" in out["skipped"][0]["reason"]
    assert old not in client.get(f"{API}/simulations", headers=admin, params={"actionable": "IMPLEMENT"}).json()["ids"]

    # The revision itself goes through as normal.
    assert _act(client, maker, new, "COMMUNICATE").status_code == 200
    assert _act(client, admin, new, "IMPLEMENT", implementation_reference="LMS-NEW").status_code == 200


def test_search_by_borrower_or_reference(client, maker, new_loan):
    loan = new_loan(maker, customer_name="JAHIR MIYA SRCHNAME", loan_account_number="SRCHB-11223")
    v = {x["scheme_type"]: x["id"] for x in client.get(f"{API}/schemes/active-versions", headers=maker).json()}
    r = client.post(f"{API}/simulations", headers=maker, json={
        "loan_account_id": loan, "scheme_version_id": v["RESCHEDULING"],
        "params": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 6}})
    assert r.status_code == 201, r.text
    sid, ref = r.json()["id"], r.json()["simulation_ref"]

    assert _item(client, maker, sid, search="miya  srchname")            # name, any case, spaces collapsed
    assert _item(client, maker, sid, search="srchb-112")                 # loan number
    assert _item(client, maker, sid, search=ref.lower())                 # proposal reference
    total = client.get(f"{API}/simulations", headers=maker, params={"search": "%SRCHNAME"}).json()["total"]
    assert total == 0                                                    # wildcards are literal
