"""Restructure status on Loan Accounts (derived from proposals), its filter, and the implemented-accounts register."""
import io

from openpyxl import load_workbook

API = "/api/v1"


def _implement(client, admin, lan, scheme_type, stop_at="IMPLEMENTED"):
    # search is a substring match (LN1 also finds LN10): pick the exact loan
    items = client.get(f"{API}/loans", params={"search": lan, "page_size": 200}, headers=admin).json()["items"]
    loan_id = next(x["id"] for x in items if x["loan_account_number"] == lan)
    v = {x["scheme_type"]: x["id"] for x in client.get(f"{API}/schemes/active-versions", headers=admin).json()}
    sid = client.post(f"{API}/simulations", headers=admin, json={
        "loan_account_id": loan_id, "scheme_version_id": v[scheme_type],
        "params": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 6}}).json()["id"]
    act = lambda a, **kw: client.post(f"{API}/simulations/{sid}/workflow", headers=admin, json={"action": a, **kw})
    for a in ("SUBMIT", "START_REVIEW", "VERIFY"):
        assert act(a).status_code == 200
    assert act("APPROVE", remarks="ok").status_code == 200
    if stop_at == "APPROVED":
        return loan_id, sid
    assert act("COMMUNICATE").status_code == 200
    assert client.post(f"{API}/simulations/{sid}/signed-acceptances", headers=admin,
                       files={"file": ("s.pdf", b"%PDF-1.4 signed")}).status_code == 201
    assert act("IMPLEMENT", implementation_reference="LMS-77").status_code == 200
    return loan_id, sid


def test_restructure_status_filter_and_register(client, admin):
    lan = client.get(f"{API}/loans", params={"page_size": 200}, headers=admin).json()["items"]
    plain = [x["loan_account_number"] for x in lan if x["restructure_status"] == "NORMAL" and not x["in_progress_ref"]
             and not x["flags"]]
    loan_id, sid = _implement(client, admin, plain[0], "RESTRUCTURING")
    busy_id, busy_sid = _implement(client, admin, plain[1], "RESCHEDULING", stop_at="APPROVED")

    one = client.get(f"{API}/loans/{loan_id}", headers=admin).json()
    assert one["restructure_status"] == "RESTRUCTURED" and one["restructured_on"] and one["restructure_ref"]

    ids = lambda **p: {x["id"] for x in client.get(f"{API}/loans", params={"page_size": 200, **p}, headers=admin).json()["items"]}
    assert loan_id in ids(restructure="RESTRUCTURED") and loan_id not in ids(restructure="RESCHEDULED")
    assert busy_id in ids(restructure="IN_PROGRESS") and busy_id not in ids(restructure="RESTRUCTURED")
    pending = ids(restructure="PENDING")
    assert loan_id not in pending and busy_id not in pending
    assert {x["id"] for x in lan if x["loan_account_number"] == plain[2]} <= pending
    assert client.get(f"{API}/loans", params={"restructure": "BOGUS"}, headers=admin).status_code == 422

    x = client.get(f"{API}/loans/export", params={"restructure": "RESTRUCTURED"}, headers=admin)
    ws = load_workbook(io.BytesIO(x.content)).active
    header = [c.value for c in next(ws.iter_rows(max_row=1))]
    hit = header.index("Restructure_Status")
    assert any(r[hit] == "Restructured" for r in ws.iter_rows(min_row=2, values_only=True))

    rep = client.get(f"{API}/reports/IMPLEMENTED_REGISTER", headers=admin).json()
    row = next(r for r in rep["rows"] if r["loan_account_number"] == plain[0])
    assert row["implementation_reference"] == "LMS-77" and row["signed_copy"].startswith("Yes")
    assert row["lms_check"] == "Awaiting LMS data after implementation"   # loan data predates implementation
    assert all(r["loan_account_number"] != plain[1] for r in rep["rows"])  # approved, not implemented
    assert client.get(f"{API}/reports/IMPLEMENTED_REGISTER", params={"date_to": "2000-01-01"},
                      headers=admin).json()["total"] == 0
    xl = client.get(f"{API}/reports/IMPLEMENTED_REGISTER/export", params={"fmt": "xlsx"}, headers=admin)
    assert xl.status_code == 200 and xl.content.startswith(b"PK")

    sims = client.get(f"{API}/simulations", params={"loan_account_id": loan_id}, headers=admin).json()["items"]
    s = next(s for s in sims if s["id"] == sid)
    assert s["implementation_reference"] == "LMS-77" and s["signed_copy"] is True and s["implemented_on"]
