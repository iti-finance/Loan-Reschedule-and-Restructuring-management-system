"""Settings: Products and States masters."""
API = "/api/v1"


def test_settings_needs_user_manage(client, maker):
    assert client.get(f"{API}/settings/products", headers=maker).status_code == 403
    assert client.get(f"{API}/settings/states", headers=maker).status_code == 403
    # but every user can read the lookups
    assert client.get(f"{API}/masters/states", headers=maker).status_code == 200


def test_seeded_states_and_usage(client, admin):
    states = {s["name"]: s for s in client.get(f"{API}/settings/states", headers=admin).json()}
    assert states["Maharashtra"]["branch_count"] >= 2   # seeded Pune + Nashik (upload tests may add more)
    prods = {p["code"]: p for p in client.get(f"{API}/settings/products", headers=admin).json()}
    assert prods["CV"]["loan_count"] >= 1
    # in use: cannot delete
    assert client.delete(f"{API}/settings/states/{states['Maharashtra']['id']}", headers=admin).status_code == 409
    assert client.delete(f"{API}/settings/products/{prods['CV']['id']}", headers=admin).status_code == 409


def test_product_lifecycle(client, admin):
    r = client.post(f"{API}/settings/products", headers=admin, json={"code": "ev", "name": "Electric Vehicle"})
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["code"] == "EV" and p["loan_count"] == 0
    assert client.post(f"{API}/settings/products", headers=admin,
                       json={"code": "EV", "name": "Other"}).status_code == 409
    u = client.patch(f"{API}/settings/products/{p['id']}", headers=admin, json={"name": "Electric Two Wheeler"})
    assert u.status_code == 200 and u.json()["name"] == "Electric Two Wheeler"
    assert client.delete(f"{API}/settings/products/{p['id']}", headers=admin).status_code == 204
    assert "EV" not in [x["code"] for x in client.get(f"{API}/masters/products", headers=admin).json()]
    # the same code can be added again after deletion
    assert client.post(f"{API}/settings/products", headers=admin,
                       json={"code": "EV", "name": "Electric Vehicle"}).status_code == 201


def test_all_indian_states_seeded(client, admin):
    states = client.get(f"{API}/settings/states", headers=admin).json()
    names = {x["name"].casefold() for x in states}
    assert {"tamil nadu", "ladakh", "puducherry", "west bengal", "maharashtra"} <= names
    assert len([x for x in states if x["name"].casefold() == "maharashtra"]) == 1


def test_state_lifecycle_and_branch_sync(client, admin):
    # made-up names: every real Indian state and UT is already seeded
    r = client.post(f"{API}/settings/states", headers=admin, json={"name": "Test Territory", "code": "tt"})
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["code"] == "TT" and s["branch_count"] == 0
    assert client.post(f"{API}/settings/states", headers=admin, json={"name": "test territory"}).status_code == 409
    assert client.post(f"{API}/settings/states", headers=admin, json={"name": "Goa"}).status_code == 409

    # a branch with a new state adds it to the master
    b = client.post(f"{API}/masters/branches", headers=admin, json={"code": "SRT01", "name": "Surat", "state": "Sample State"})
    assert b.status_code == 201, b.text
    names = [x["name"] for x in client.get(f"{API}/masters/states", headers=admin).json()]
    assert "Sample State" in names

    # renaming a state renames it on its branches
    st = next(x for x in client.get(f"{API}/settings/states", headers=admin).json() if x["name"] == "Sample State")
    assert st["branch_count"] == 1
    u = client.patch(f"{API}/settings/states/{st['id']}", headers=admin, json={"name": "Sample State Renamed", "code": "SS"})
    assert u.status_code == 200, u.text
    br = next(x for x in client.get(f"{API}/masters/branches", headers=admin).json() if x["code"] == "SRT01")
    assert br["state"] == "Sample State Renamed"

    assert client.delete(f"{API}/settings/states/{s['id']}", headers=admin).status_code == 204


def test_state_spelling_is_not_duplicated(client, admin):
    """A branch typed as 'MAHARASHTRA' uses the existing 'Maharashtra', not a second state."""
    b = client.post(f"{API}/masters/branches", headers=admin,
                    json={"code": "KOL01", "name": "Kolhapur", "state": "  MAHARASHTRA "})
    assert b.status_code == 201, b.text
    assert b.json()["state"] == "Maharashtra"
    names = [x["name"].lower() for x in client.get(f"{API}/masters/states", headers=admin).json()]
    assert names.count("maharashtra") == 1
