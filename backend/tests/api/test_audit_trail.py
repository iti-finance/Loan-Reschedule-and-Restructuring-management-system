"""Audit trail: filters, entity names, facets, CSV export, and user edits that record what changed."""
from datetime import datetime, timedelta, timezone

API = "/api/v1"


def _user_id(client, admin, username):
    users = client.get(f"{API}/users", headers=admin).json()
    return next(u["id"] for u in users if u["username"] == username)


def test_user_edit_records_changed_fields_and_name(client, admin):
    uid = _user_id(client, admin, "maker1")
    r = client.patch(f"{API}/users/{uid}", json={"designation": "Senior officer"}, headers=admin)
    assert r.status_code == 200, r.text
    logs = client.get(f"{API}/audit-logs", params={"action": "USER_UPDATED", "entity_type": "user", "entity_id": str(uid)},
                      headers=admin).json()["items"]
    row = logs[0]
    assert row["new"]["designation"] == "Senior officer" and row["old"]["designation"] != "Senior officer"
    assert "password_reset" not in row["new"]
    assert row["entity_label"] == r.json()["full_name"]


def test_filters_by_several_actions_user_and_time(client, admin):
    now = datetime.now(timezone.utc)
    p = {"action": "LOGIN_SUCCESS,LOGIN_FAILED", "user": "admin",
         "since": (now - timedelta(days=1)).isoformat(), "until": (now + timedelta(minutes=5)).isoformat()}
    items = client.get(f"{API}/audit-logs", params=p, headers=admin).json()["items"]
    assert items and all(i["action"] in ("LOGIN_SUCCESS", "LOGIN_FAILED") and i["user"] == "admin" for i in items)
    future = client.get(f"{API}/audit-logs", params={"since": (now + timedelta(days=1)).isoformat()}, headers=admin).json()
    assert future["total"] == 0


def test_facets_and_permission(client, admin, maker):
    f = client.get(f"{API}/audit-logs/facets", headers=admin).json()
    assert "LOGIN_SUCCESS" in f["actions"] and "user" in f["entity_types"]
    assert any(u["username"] == "admin" for u in f["users"])
    assert client.get(f"{API}/audit-logs/facets", headers=maker).status_code == 403
    assert client.get(f"{API}/audit-logs/export.csv", headers=maker).status_code == 403


def test_csv_export(client, admin):
    uid = _user_id(client, admin, "maker1")
    client.patch(f"{API}/users/{uid}", json={"designation": "Officer CSV"}, headers=admin)
    r = client.get(f"{API}/audit-logs/export.csv", params={"action": "USER_UPDATED", "entity_id": str(uid)}, headers=admin)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    text = r.content.decode("utf-8-sig")
    lines = text.splitlines()
    assert lines[0].lstrip('"').startswith("# ") and "exported by" in lines[0]  # one cell, quoted when filters have commas
    assert lines[1].startswith("When (UTC),User,Action")
    assert 'designation: ' in text and '"Officer CSV"' in text
    exported = client.get(f"{API}/audit-logs", params={"action": "AUDIT_EXPORTED"}, headers=admin).json()["items"]
    assert exported and exported[0]["user"] == "admin"
