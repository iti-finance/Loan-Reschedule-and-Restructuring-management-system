"""Request access from the sign-in page, administrator approval, emailed invitation, account activation."""
from urllib.parse import parse_qs, urlparse

import pytest

from app.core.config import settings
from app.services import account_links

API = "/api/v1"
PASSWORD = "Joiner@New2026"


@pytest.fixture
def outbox(monkeypatch):
    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(account_links, "send_email", lambda to, subject, text: sent.append((to, subject, text)))
    return sent


def _request(client, email, **extra):
    body = {"full_name": "New Joiner", "email": email, "employee_code": "E900", "branch": "Akola", **extra}
    return client.post(f"{API}/auth/request-access", json=body)


def _pending(client, admin, email):
    rows = client.get(f"{API}/access-requests", params={"status": "PENDING"}, headers=admin).json()
    return next(r for r in rows if r["email"] == email)


def _approve_body(email, **extra):
    return {"username": email.split("@")[0], "full_name": "New Joiner", "email": email, "role_code": "MAKER",
            "branch_id": 1, **extra}   # a Maker works at one branch


def _token(mail: str) -> str:
    url = next(w for w in mail.split() if "/activate?token=" in w)
    return parse_qs(urlparse(url).query)["token"][0]


def test_request_approve_invite_activate(client, admin, outbox):
    email = "joiner.one@example.com"
    r = _request(client, email.upper())
    assert r.status_code == 200 and "administrator will review" in r.json()["message"]
    before = client.get(f"{API}/access-requests/count", headers=admin).json()["pending"]
    assert before >= 1
    req = _pending(client, admin, email)
    assert req["branch_text"] == "Akola" and req["employee_code"] == "E900"

    # no account until approval: signing in is impossible
    assert client.post(f"{API}/auth/login", data={"username": email, "password": PASSWORD}).status_code == 401

    r = client.post(f"{API}/access-requests/{req['id']}/approve", json=_approve_body(email), headers=admin)
    assert r.status_code == 201, r.text
    assert r.json()["activation_pending"] is True and r.json()["role"]["code"] == "MAKER"
    assert client.get(f"{API}/access-requests/count", headers=admin).json()["pending"] == before - 1
    assert len(outbox) == 1 and outbox[0][0] == email
    token = _token(outbox[0][2])

    # an invitation link is not a reset link, and vice versa
    assert client.post(f"{API}/auth/reset-password/check", json={"token": token}).status_code == 400
    assert client.post(f"{API}/auth/activate/check", json={"token": token}).json()["email"] == email
    assert client.post(f"{API}/auth/activate", json={"token": token, "new_password": "weak"}).status_code == 422
    assert client.post(f"{API}/auth/activate", json={"token": token, "new_password": PASSWORD}).status_code == 200
    login = client.post(f"{API}/auth/login", data={"username": email, "password": PASSWORD})
    assert login.status_code == 200 and login.json()["must_change_password"] is False
    assert login.json()["user"]["activation_pending"] is False
    # works once; deciding again is refused
    assert client.post(f"{API}/auth/activate", json={"token": token, "new_password": "Other@Pass2026"}).status_code == 400
    assert client.post(f"{API}/access-requests/{req['id']}/reject", json={}, headers=admin).status_code == 409


def test_same_answer_and_nothing_created_for_known_or_pending_email(client, admin, outbox):
    known = _request(client, "admin@lrrms.local")  # may or may not be a real account: the answer must not tell
    first = _request(client, "joiner.dup@example.com")
    again = _request(client, "joiner.dup@example.com")
    assert known.json() == first.json() == again.json()
    rows = [r for r in client.get(f"{API}/access-requests", headers=admin).json() if r["email"] == "joiner.dup@example.com"]
    assert len(rows) == 1


def test_reject_with_reason(client, admin, outbox):
    email = "joiner.reject@example.com"
    _request(client, email)
    req = _pending(client, admin, email)
    r = client.post(f"{API}/access-requests/{req['id']}/reject", json={"reason": "Not an employee"}, headers=admin)
    assert r.status_code == 200 and r.json()["status"] == "REJECTED" and r.json()["decision_reason"] == "Not an employee"
    assert r.json()["decided_by"]
    assert outbox and outbox[-1][0] == email and "Not an employee" in outbox[-1][2]


def test_only_user_managers_see_requests(client, maker):
    assert client.get(f"{API}/access-requests", headers=maker).status_code == 403
    assert client.get(f"{API}/access-requests/count", headers=maker).status_code == 403


def test_admin_new_user_invite_and_resend(client, admin, outbox):
    body = {"username": "invited.user", "full_name": "Invited User", "email": "invited.user@example.com",
            "role_code": "CHECKER", "send_invite": True}
    r = client.post(f"{API}/users", json=body, headers=admin)
    assert r.status_code == 201, r.text
    uid = r.json()["id"]
    first = _token(outbox[-1][2])
    assert client.post(f"{API}/users/{uid}/invite", headers=admin).status_code == 200
    second = _token(outbox[-1][2])
    assert client.post(f"{API}/auth/activate/check", json={"token": first}).status_code == 400   # replaced
    assert client.post(f"{API}/auth/activate/check", json={"token": second}).status_code == 200


def test_temporary_password_still_works_and_invites_need_email(client, admin, monkeypatch):
    body = {"username": "temp.user", "full_name": "Temp User", "email": "temp.user@example.com", "role_code": "MAKER",
            "branch_id": 1}
    assert client.post(f"{API}/users", json={**body, "password": "short"}, headers=admin).status_code == 422
    r = client.post(f"{API}/users", json={**body, "password": "Temp@Pass2026"}, headers=admin)
    assert r.status_code == 201 and r.json()["activation_pending"] is False
    monkeypatch.setattr(settings, "ENVIRONMENT", "uat")
    monkeypatch.setattr(settings, "SMTP_HOST", "")
    r = client.post(f"{API}/users", json={**body, "username": "temp.two", "email": "temp.two@example.com", "send_invite": True},
                    headers=admin)
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVITES_DISABLED"


def test_bulk_user_upload(client, admin, maker):
    """Users from the filled-in template: valid rows are created with temporary passwords, the rest skipped."""
    import io as _io

    from openpyxl import Workbook, load_workbook
    t = client.get(f"{API}/users/bulk-template.xlsx", headers=admin)
    assert t.status_code == 200
    wb = load_workbook(_io.BytesIO(t.content))
    assert [c.value for c in wb["Users"][1]][:3] == ["Full_Name", "Email", "Username"]
    assert {"Roles", "Branches", "How to fill"} <= set(wb.sheetnames)
    assert client.get(f"{API}/users/bulk-template.xlsx", headers=maker).status_code == 403

    extra = next(b["code"] for b in client.get(f"{API}/masters/branches", headers=admin).json() if b["code"] != "PUN01")
    wb = Workbook()
    ws = wb.active
    ws.append(["Full_Name", "Email", "Username", "Employee_Code", "Designation", "Role", "Location", "Branch",
               "Additional_Branches"])
    ws.append(["Bulk One", "bulk.one@example.com", None, 5501, "Officer", "Maker", None, "PUN01", f"{extra}, PUN01"])  # branch -> Branch
    ws.append(["Bulk Two", "bulk.two@example.com", "btwo", None, None, "CHECKER", "Head office", None])
    ws.append(["Bulk Three", "bulk.three@example.com", None, None, None, "Maker", "Head office", None])  # Maker needs branch
    ws.append(["Bulk Four", "maker1@example.com", None, None, None, "Checker", None, None])             # email taken
    ws.append(["Bulk Five", "bulk.one@example.com", "other", None, None, "Checker", None, None])        # repeated in file
    ws.append(["Bulk Six", "not-an-email", None, None, None, "Checker", None, None])
    ws.append(["Bulk Seven", "bulk.seven@example.com", None, None, None, "Wizard", None, None])
    ws.append(["Bulk Eight", "bulk.eight@example.com", None, None, None, "Checker", "Branch", "Nowhere"])
    ws.append(["Bulk Nine", "bulk.nine@example.com", None, None, None, "Checker", "Head office", None, extra])  # HO + extra
    ws.append(["Bulk Ten", "bulk.ten@example.com", None, None, None, "Maker", None, "PUN01", "Atlantis"])
    buf = _io.BytesIO()
    wb.save(buf)
    up = lambda h, **form: client.post(f"{API}/users/bulk-upload", headers=h, data=form,
                                       files={"file": ("users.xlsx", buf.getvalue())})
    assert up(maker, delivery="password").status_code == 403
    r = up(admin, delivery="password")
    assert r.status_code == 200, r.text
    out = r.json()
    assert [c["email"] for c in out["created"]] == ["bulk.one@example.com", "bulk.two@example.com"]
    one = out["created"][0]
    assert one["username"] == "bulk.one" and one["branch"] != "Head office" and one["temporary_password"]
    assert len(one["additional_branches"]) == 1   # the home branch is not repeated
    assert out["created"][1]["branch"] == "Head office"
    reasons = {s["row"]: s["reason"] for s in out["skipped"]}
    assert sorted(reasons) == [4, 5, 6, 7, 8, 9, 10, 11]
    assert "branch" in reasons[4] and "already" in reasons[5] and "more than once" in reasons[6]
    assert "Unknown role" in reasons[8] and "Unknown branch" in reasons[9]
    assert "Branch users" in reasons[10] and "Unknown additional branch 'Atlantis'" in reasons[11]
    login = client.post(f"{API}/auth/login", data={"username": "bulk.one@example.com", "password": one["temporary_password"]})
    assert login.status_code == 200
    users = {u["email"]: u for u in client.get(f"{API}/users", headers=admin).json()}
    assert users["bulk.one@example.com"]["employee_code"] == "5501"
    assert [b["code"] for b in users["bulk.one@example.com"]["additional_branches"]] == [extra]
