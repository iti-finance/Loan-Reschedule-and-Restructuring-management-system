"""Role management: create, edit, branch restriction, delete and the Administrator safeguards."""
from conftest import PASSWORD

API = "/api/v1"


def _role(client, admin, code):
    return next(r for r in client.get(f"{API}/roles", headers=admin).json() if r["code"] == code)


def test_admin_role_has_every_permission(client, admin):
    perms = client.get(f"{API}/permissions", headers=admin).json()
    adm = _role(client, admin, "ADMIN")
    assert adm["is_system"] and sorted(adm["permissions"]) == sorted(p["code"] for p in perms)
    assert _role(client, admin, "MAKER")["branch_restricted"] is True


def test_admin_can_toggle_proposal_pdf_for_maker(client, admin, maker):
    """A branch-restricted Maker can use the PDF endpoint only while the admin grants its permission."""
    perms = {p["code"]: p for p in client.get(f"{API}/permissions", headers=admin).json()}
    assert perms["proposal:generate"]["description"] == "Download borrower proposal PDF"
    assert "head_office_only" not in perms["proposal:generate"]
    role = _role(client, admin, "MAKER")
    assert role["branch_restricted"] and "proposal:generate" not in role["permissions"]
    url = f"{API}/simulations/0/proposal.pdf"
    assert client.get(url, headers=maker).status_code == 403
    granted = client.patch(f"{API}/roles/{role['id']}", headers=admin,
                           json={"permissions": role["permissions"] + ["proposal:generate"]})
    assert granted.status_code == 200, granted.text
    try:
        assert "proposal:generate" in granted.json()["permissions"]
        assert client.get(url, headers=maker).status_code == 404  # authorised; proposal does not exist
    finally:
        revoked = client.patch(f"{API}/roles/{role['id']}", headers=admin,
                               json={"permissions": role["permissions"]})
        assert revoked.status_code == 200
    assert client.get(url, headers=maker).status_code == 403


def test_branch_role_can_hold_proposal_pdf_permission(client, admin):
    r = client.post(f"{API}/roles", headers=admin, json={"code": "HO_TEST", "name": "Branch PDF", "branch_restricted": True,
                                                         "permissions": ["loan:read", "proposal:generate"]})
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    ok = client.patch(f"{API}/roles/{rid}", headers=admin, json={"permissions": ["loan:read"]})
    assert ok.status_code == 200
    assert client.patch(f"{API}/roles/{rid}", headers=admin, json={"name": "Renamed"}).status_code == 200
    assert client.delete(f"{API}/roles/{rid}", headers=admin).status_code == 204


def test_only_user_managers_see_roles(client, maker):
    assert client.get(f"{API}/roles", headers=maker).status_code == 403


def test_custom_role_lifecycle(client, admin):
    r = client.post(f"{API}/roles", headers=admin, json={
        "code": "branch_head", "name": "Branch Head", "branch_restricted": True,
        "permissions": ["loan:read", "dashboard:view"]})
    assert r.status_code == 201, r.text
    role = r.json()
    assert role["code"] == "BRANCH_HEAD" and role["permissions"] == ["dashboard:view", "loan:read"]

    assert client.post(f"{API}/roles", headers=admin, json={"code": "BRANCH_HEAD", "name": "Dup"}).status_code == 409
    bad = client.patch(f"{API}/roles/{role['id']}", headers=admin, json={"permissions": ["no:such"]})
    assert bad.status_code == 422

    upd = client.patch(f"{API}/roles/{role['id']}", headers=admin,
                       json={"permissions": ["loan:read", "report:view", "dashboard:view"]})
    assert upd.status_code == 200 and "report:view" in upd.json()["permissions"]

    # A user in the custom role gets exactly its permissions
    branches = client.get(f"{API}/masters/branches", headers=admin).json()
    u = client.post(f"{API}/users", headers=admin, json={
        "username": "bhead1", "full_name": "Branch Head One", "email": "bhead1@example.com", "role_code": "BRANCH_HEAD",
        "branch_id": branches[0]["id"], "password": PASSWORD})
    assert u.status_code == 201, u.text
    assert sorted(u.json()["permissions"]) == ["dashboard:view", "loan:read", "report:view"]

    # Cannot delete while assigned
    assert client.delete(f"{API}/roles/{role['id']}", headers=admin).status_code == 409


def test_unused_role_can_be_deleted(client, admin):
    r = client.post(f"{API}/roles", headers=admin, json={"code": "TEMP_ROLE", "name": "Temporary"}).json()
    assert client.delete(f"{API}/roles/{r['id']}", headers=admin).status_code == 204
    assert all(x["code"] != "TEMP_ROLE" for x in client.get(f"{API}/roles", headers=admin).json())


def test_built_in_workflow_roles_cannot_be_deleted(client, admin):
    """Maker, Checker and Approver can be edited but not deleted, even with nobody assigned; the seed gives each
    a one-line description."""
    for code in ("MAKER", "CHECKER", "APPROVER"):
        r = _role(client, admin, code)
        assert r["built_in"] is True and r["description"]
        res = client.delete(f"{API}/roles/{r['id']}", headers=admin)
        assert res.status_code == 422 and res.json()["error"]["code"] == "BUILT_IN_ROLE", res.text
    custom = client.post(f"{API}/roles", headers=admin, json={"code": "TEMP_BUILTIN_CHECK", "name": "Temp"}).json()
    assert custom["built_in"] is False
    assert client.delete(f"{API}/roles/{custom['id']}", headers=admin).status_code == 204


def test_administrator_role_is_protected(client, admin):
    adm = _role(client, admin, "ADMIN")
    assert client.patch(f"{API}/roles/{adm['id']}", headers=admin, json={"permissions": ["loan:read"]}).status_code == 422
    assert client.delete(f"{API}/roles/{adm['id']}", headers=admin).status_code == 422
    ok = client.patch(f"{API}/roles/{adm['id']}", headers=admin, json={"description": "Full access"})
    assert ok.status_code == 200 and ok.json()["description"] == "Full access"


def test_unknown_role_rejected_for_user(client, admin):
    r = client.post(f"{API}/users", headers=admin, json={
        "username": "ghost", "full_name": "Ghost User", "email": "ghost@example.com", "role_code": "NOPE",
        "password": PASSWORD})
    assert r.status_code == 422
