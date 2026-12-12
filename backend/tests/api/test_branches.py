"""Settings > Branches: add, edit, delete, and add/update from the Excel template."""
import io

from openpyxl import Workbook, load_workbook

API = "/api/v1"


def _xlsx(rows) -> bytes:
    wb = Workbook()
    for r in rows:
        wb.active.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_branch_crud(client, admin, maker):
    assert client.get(f"{API}/settings/branches", headers=maker).status_code == 403
    listed = {b["code"]: b for b in client.get(f"{API}/settings/branches", headers=admin).json()}
    assert listed["PUN01"]["loan_count"] > 0 and listed["PUN01"]["user_count"] > 0

    r = client.post(f"{API}/settings/branches", headers=admin,
                    json={"code": " sat01 ", "name": "Satara", "state": "maharashtra", "region": "West"})
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["code"] == "SAT01" and b["state"].lower() == "maharashtra"   # the State master's spelling
    assert client.post(f"{API}/settings/branches", headers=admin,
                       json={"code": "SAT01", "name": "Other", "state": "Goa"}).status_code == 409
    assert client.post(f"{API}/settings/branches", headers=admin,
                       json={"code": "SAT02", "name": "satara", "state": "Goa"}).status_code == 409   # same name
    assert client.post(f"{API}/settings/branches", headers=admin,
                       json={"code": "BAD CODE", "name": "X Branch", "state": "Goa"}).status_code == 422

    r = client.patch(f"{API}/settings/branches/{b['id']}", headers=admin, json={"name": "Satara City", "state": "Goa"})
    assert r.status_code == 200 and r.json()["name"] == "Satara City" and r.json()["code"] == "SAT01"
    assert "goa" in {s["name"].lower() for s in client.get(f"{API}/settings/states", headers=admin).json()}

    assert client.delete(f"{API}/settings/branches/{listed['PUN01']['id']}", headers=admin).status_code == 409
    assert client.delete(f"{API}/settings/branches/{b['id']}", headers=admin).status_code == 204
    assert "SAT01" not in {x["code"] for x in client.get(f"{API}/settings/branches", headers=admin).json()}


def test_inactive_branch(client, admin, new_loan):
    """An inactive branch keeps its loans and users but gets no new loans or users; reactivating restores it."""
    import pytest
    r = client.post(f"{API}/settings/branches", headers=admin, json={"code": "RET01", "name": "Retired Town", "state": "Goa"})
    b = r.json()
    assert b["is_active"] is True
    loan_id = new_loan(admin, branch_code="RET01")
    user = client.post(f"{API}/users", headers=admin, json={
        "username": "retuser", "full_name": "Ret User", "email": "retuser@example.com", "password": "Lrrms@Demo2026",
        "role_code": "MAKER", "branch_id": b["id"]}).json()

    r = client.patch(f"{API}/settings/branches/{b['id']}", headers=admin, json={"name": "Retired Town", "state": "Goa",
                                                                               "is_active": False})
    assert r.status_code == 200 and r.json()["is_active"] is False
    assert any(x["code"] == "RET01" and not x["is_active"] for x in client.get(f"{API}/masters/branches", headers=admin).json())
    with pytest.raises(AssertionError, match="BRANCH_INACTIVE"):          # no new loans
        new_loan(admin, branch_code="RET01")
    assert client.get(f"{API}/loans/{loan_id}", headers=admin).status_code == 200   # existing loan kept
    r = client.post(f"{API}/users", headers=admin, json={
        "username": "retuser2", "full_name": "Ret User 2", "email": "retuser2@example.com", "password": "Lrrms@Demo2026",
        "role_code": "MAKER", "branch_id": b["id"]})
    assert r.json()["error"]["code"] == "BRANCH_INACTIVE"                 # no new users
    # a user already there keeps it, and can still be edited
    assert client.patch(f"{API}/users/{user['id']}", headers=admin, json={"full_name": "Ret User B"}).status_code == 200
    # a branch left out of the edit form stays as it is (status is not reset by a rename)
    r = client.patch(f"{API}/settings/branches/{b['id']}", headers=admin, json={"name": "Retired City", "state": "Goa"})
    assert r.json()["is_active"] is False

    client.patch(f"{API}/settings/branches/{b['id']}", headers=admin, json={"name": "Retired City", "state": "Goa", "is_active": True})
    assert new_loan(admin, branch_code="RET01")


def test_branch_upload_status(client, admin):
    """The optional Status column sets Active / Inactive; blank leaves it unchanged; anything else is skipped."""
    up = lambda rows: client.post(f"{API}/settings/branches/upload", headers=admin,
                                  files={"file": ("b.xlsx", _xlsx([["Branch_Code", "Branch_Name", "State", "Status"], *rows]))}).json()
    out = up([["STA01", "Status One", "Goa", "Inactive"], ["STA02", "Status Two", "Goa", None], ["STA03", "Status 3", "Goa", "Closed"]])
    assert [x["code"] for x in out["created"]] == ["STA01", "STA02"] and "Active or Inactive" in out["skipped"][0]["reason"]
    status = lambda: {b["code"]: b["is_active"] for b in client.get(f"{API}/settings/branches", headers=admin).json()}
    assert status()["STA01"] is False and status()["STA02"] is True
    out = up([["STA01", "Status One", "Goa", None]])        # blank: unchanged
    assert [x["code"] for x in out["unchanged"]] == ["STA01"] and status()["STA01"] is False
    up([["STA01", "Status One", "Goa", "Active"]])
    assert status()["STA01"] is True


def test_branch_bulk_delete(client, admin, maker):
    """Delete all: unused branches are deleted, branches used by loans or users are kept with the reason."""
    ids = [client.post(f"{API}/settings/branches", headers=admin,
                       json={"code": f"DEL0{i}", "name": f"Delete Me {i}", "state": "Goa"}).json()["id"] for i in (1, 2)]
    pun = next(b for b in client.get(f"{API}/settings/branches", headers=admin).json() if b["code"] == "PUN01")
    body = {"ids": [*ids, pun["id"], 999999]}
    assert client.post(f"{API}/settings/branches/bulk-delete", headers=maker, json=body).status_code == 403
    r = client.post(f"{API}/settings/branches/bulk-delete", headers=admin, json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["deleted"] == ["DEL01", "DEL02"]
    reasons = {s["id"]: s["reason"] for s in out["skipped"]}
    assert "loan account" in reasons[pun["id"]] and reasons[999999] == "Not found"
    codes = {b["code"] for b in client.get(f"{API}/settings/branches", headers=admin).json()}
    assert "PUN01" in codes and not {"DEL01", "DEL02"} & codes
    assert client.post(f"{API}/settings/branches/bulk-delete", headers=admin, json={"ids": []}).status_code == 422


def test_branch_upload(client, admin, maker):
    t = client.get(f"{API}/settings/branches/template.xlsx", headers=admin)
    assert t.status_code == 200
    wb = load_workbook(io.BytesIO(t.content))
    assert [c.value for c in wb["Branches"][1]] == ["Branch_Code", "Branch_Name", "State", "Region", "Status"]
    assert "PUN01" in [r[0].value for r in wb["Branches"].iter_rows(min_row=2)]   # pre-filled with current branches
    assert {"How to fill", "States"} <= set(wb.sheetnames)

    content = _xlsx([
        ["Branch_Code", "Branch_Name", "State", "Region"],
        ["upl01", "Upload Town", "Maharashtra", "West"],   # new (code upper-cased)
        ["NSK01", "Nashik Road", "Maharashtra", None],     # existing: renamed
        ["IND01", "Indore", "Madhya Pradesh", None],       # existing: no change
        ["UPL01", "Upload Town 2", "Maharashtra", None],   # repeated code
        [None, "No Code", "Goa", None],
        ["BAD CODE", "Bad", "Goa", None],
        ["GOA01", "Panaji", None, None],                   # state missing
        ["JAI02", "Jaipur", "Rajasthan", None],            # name used by JAI01
        ["UPL02", "Upload City", "Vidarbha", None],           # new state is added
    ])
    up = lambda h: client.post(f"{API}/settings/branches/upload", headers=h,
                               files={"file": ("branches.xlsx", content)})
    assert up(maker).status_code == 403
    r = up(admin)
    assert r.status_code == 200, r.text
    out = r.json()
    assert [x["code"] for x in out["created"]] == ["UPL01", "UPL02"]
    assert [x["code"] for x in out["updated"]] == ["NSK01"]
    assert [x["code"] for x in out["unchanged"]] == ["IND01"]
    reasons = {s["row"]: s["reason"] for s in out["skipped"]}
    assert sorted(reasons) == [5, 6, 7, 8, 9]
    assert "more than once" in reasons[5] and "Branch_Code is required" in reasons[6]
    assert "letters, digits" in reasons[7] and "State is required" in reasons[8] and "already named" in reasons[9]
    assert "vidarbha" in {s["name"].lower() for s in client.get(f"{API}/settings/states", headers=admin).json()}

    # put Nashik's name back for the other tests
    nsk = next(b for b in client.get(f"{API}/settings/branches", headers=admin).json() if b["code"] == "NSK01")
    client.patch(f"{API}/settings/branches/{nsk['id']}", headers=admin, json={"name": "Nashik", "state": "Maharashtra"})
    assert client.post(f"{API}/settings/branches/upload", headers=admin,
                       files={"file": ("b.xlsx", _xlsx([["Code", "Name"], ["X1", "Y"]]))}).json()["error"]["code"] == "MISSING_COLUMNS"
