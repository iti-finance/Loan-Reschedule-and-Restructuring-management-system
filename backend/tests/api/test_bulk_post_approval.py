"""Bulk "mark communicated" and "record LMS implementation" on the Proposals list."""
import io

from openpyxl import Workbook, load_workbook

API = "/api/v1"


def _approved(client, maker, admin, months, loan_id):
    v = {x["scheme_type"]: x["id"] for x in client.get(f"{API}/schemes/active-versions", headers=admin).json()}
    r = client.post(f"{API}/simulations", headers=maker, json={
        "loan_account_id": loan_id, "scheme_version_id": v["RESCHEDULING"],
        "params": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": months}})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    assert client.post(f"{API}/simulations/{sid}/workflow", headers=maker, json={"action": "SUBMIT"}).status_code == 200
    assert client.post(f"{API}/simulations/bulk-approve", headers=admin, json={"ids": [sid]}).json()["approved"]
    return sid


def _sign(client, admin, sid):
    r = client.post(f"{API}/simulations/{sid}/signed-acceptances", headers=admin,
                    files={"file": ("s.pdf", b"%PDF-1.4 signed")})
    assert r.status_code == 201, r.text


def test_bulk_communicate_then_implement(client, maker, approver, admin, new_loan):
    a, b, c = (_approved(client, maker, admin, m, new_loan(maker)) for m in (6, 7, 8))
    status = lambda sid: client.get(f"{API}/simulations/{sid}", headers=admin).json()["status"]
    ref = lambda sid: client.get(f"{API}/simulations/{sid}", headers=admin).json()["simulation_ref"]

    sel = client.get(f"{API}/simulations", headers=admin, params={"actionable": "COMMUNICATE"}).json()
    assert {a, b, c} <= set(sel["ids"])
    assert client.get(f"{API}/simulations", headers=admin, params={"actionable": "BOGUS"}).status_code == 422

    # The approver role can implement but not communicate (that is the maker's step).
    body = {"action": "COMMUNICATE", "ids": [a, b]}
    assert client.post(f"{API}/simulations/bulk-workflow", headers=approver, json=body).status_code == 403
    out = client.post(f"{API}/simulations/bulk-workflow", headers=maker, json={**body, "remarks": "Letters sent"}).json()
    assert out["done"] == [ref(a), ref(b)] and out["skipped"] == []
    assert status(a) == status(b) == "COMMUNICATED" and status(c) == "APPROVED"
    again = client.post(f"{API}/simulations/bulk-workflow", headers=maker, json=body).json()
    assert again["done"] == [] and len(again["skipped"]) == 2   # already communicated

    # Both communicated ones are ready, with or without the signed copy.
    _sign(client, admin, a)
    ready = client.get(f"{API}/simulations", headers=admin, params={"actionable": "IMPLEMENT"}).json()["ids"]
    assert a in ready and b in ready and c not in ready

    impl = {"action": "IMPLEMENT", "ids": [a, b, c]}
    assert client.post(f"{API}/simulations/bulk-workflow", headers=approver, json=impl).status_code == 422  # no ref
    out = client.post(f"{API}/simulations/bulk-workflow", headers=approver,
                      json={**impl, "implementation_reference": "LMS-BATCH-1"}).json()
    assert out["done"] == [ref(a), ref(b)]
    reasons = {s["simulation_ref"]: s["reason"] for s in out["skipped"]}
    assert list(reasons) == [ref(c)] and "APPROVED" in reasons[ref(c)]
    assert status(a) == status(b) == "IMPLEMENTED"

    # b was implemented without its signed copy: flagged "signed copy pending" until it is uploaded.
    pending = lambda: {s["id"] for s in client.get(f"{API}/simulations", headers=admin,
                                                    params={"attention": "awaiting_signed_copy"}).json()["items"]}
    assert b in pending() and a not in pending()
    _sign(client, admin, b)
    assert b not in pending()


def test_bulk_implement_from_excel(client, maker, approver, admin, new_loan):
    a, b = (_approved(client, maker, admin, m, new_loan(maker)) for m in (6, 7))
    assert client.post(f"{API}/simulations/bulk-workflow", headers=maker,
                       json={"action": "COMMUNICATE", "ids": [a, b]}).status_code == 200
    _sign(client, admin, a)
    _sign(client, admin, b)
    ref = lambda sid: client.get(f"{API}/simulations/{sid}", headers=admin).json()["simulation_ref"]

    t = client.post(f"{API}/simulations/implement-template.xlsx", headers=approver, json={"ids": [a, b]})
    assert t.status_code == 200, t.text
    ws = load_workbook(io.BytesIO(t.content)).active
    rows = list(ws.iter_rows(values_only=True))
    assert rows[0][0] == "Simulation_Ref" and rows[0][-1] == "LMS_Reference"
    assert {r[0] for r in rows[1:]} == {ref(a), ref(b)}

    wb = Workbook()
    ws = wb.active
    ws.append(["Simulation_Ref", "LMS_Reference"])
    ws.append([ref(a), "LMS-A"])
    ws.append([ref(b), ""])                 # left blank: not touched
    ws.append(["SIM-NOPE", "LMS-X"])
    buf = io.BytesIO()
    wb.save(buf)
    up = lambda h: client.post(f"{API}/simulations/bulk-implement-upload", headers=h, files={"file": ("refs.xlsx", buf.getvalue())})
    assert up(maker).status_code == 403
    r = up(approver)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["done"] == [ref(a)]
    assert [s["simulation_ref"] for s in out["skipped"]] == ["SIM-NOPE"]
    a_now = client.get(f"{API}/simulations/{a}", headers=admin).json()
    assert a_now["status"] == "IMPLEMENTED"
    assert client.get(f"{API}/simulations/{b}", headers=admin).json()["status"] == "COMMUNICATED"


def test_relief_only_once_per_loan(client, maker, admin, new_loan):
    """Once a proposal on a loan is implemented, no new simulation, and no other proposal on it can be implemented."""
    loan = new_loan(maker)
    first, second = (_approved(client, maker, admin, m, loan) for m in (6, 7))
    for sid in (first, second):
        assert client.post(f"{API}/simulations/{sid}/workflow", headers=maker, json={"action": "COMMUNICATE"}).status_code == 200
    act = lambda sid: client.post(f"{API}/simulations/{sid}/workflow", headers=admin,
                                  json={"action": "IMPLEMENT", "implementation_reference": "LMS-ONCE"})
    assert act(first).status_code == 200
    r = act(second)
    assert r.status_code == 409 and r.json()["error"]["code"] == "RELIEF_ALREADY_GIVEN"
    assert "IMPLEMENT" not in client.get(f"{API}/simulations/{second}", headers=admin).json()["allowed_actions"]

    v = {x["scheme_type"]: x["id"] for x in client.get(f"{API}/schemes/active-versions", headers=admin).json()}
    params = {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 6}
    r = client.post(f"{API}/simulations", headers=maker, json={
        "loan_account_id": loan, "scheme_version_id": v["RESTRUCTURING"], "params": params})
    assert r.status_code == 409 and r.json()["error"]["code"] == "RELIEF_ALREADY_GIVEN"
    r = client.post(f"{API}/simulations/preview", headers=maker, json={
        "loan_account_id": loan, "rescheduling_scheme_version_id": v["RESCHEDULING"], "rescheduling": params})
    assert r.status_code == 409 and "only once" in r.json()["error"]["message"]
