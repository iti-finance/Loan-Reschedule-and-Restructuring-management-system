"""Repayment schedules page: single-loan search, uploaded loan lists, Excel and ZIP downloads (approved only)."""
import io
import zipfile

from openpyxl import Workbook, load_workbook

from tests.api.test_schedule_upload import _create_loan

API = "/api/v1"
BASE = f"{API}/repayment-schedules"


def _proposal(client, maker, loan_id, months):
    v = {x["scheme_type"]: x["id"] for x in client.get(f"{API}/schemes/active-versions", headers=maker).json()}
    r = client.post(f"{API}/simulations", headers=maker, json={
        "loan_account_id": loan_id, "scheme_version_id": v["RESCHEDULING"],
        "params": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": months}})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _approve(client, sid, maker, checker, approver):
    for h, a in ((maker, "SUBMIT"), (checker, "START_REVIEW"), (checker, "VERIFY"), (approver, "APPROVE")):
        r = client.post(f"{API}/simulations/{sid}/workflow", headers=h, json={"action": a, "remarks": "ok"})
        assert r.status_code == 200, r.text


def _file(rows, header="Loan account number"):
    wb = Workbook()
    ws = wb.active
    if header:
        ws.append([header])
    for r in rows:
        ws.append([r])
    buf = io.BytesIO()
    wb.save(buf)
    return {"file": ("loans.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}


def test_bulk_check_and_downloads(client, maker, maker2, checker, approver, admin):
    approved = _create_loan(client, maker, "RSD0000001")
    sid = _proposal(client, maker, approved, 6)
    _approve(client, sid, maker, checker, approver)
    draft_only = _create_loan(client, maker, "RSD0000002")
    _proposal(client, maker, draft_only, 6)
    _create_loan(client, maker, "RSD0000003")          # no proposal at all

    files = _file(["RSD0000001", "rsd0000001", "RSD0000002", "RSD0000003", "NOSUCHLOAN", ""])
    r = client.post(f"{BASE}/check", files=files, headers=maker)
    assert r.status_code == 200, r.text
    c = r.json()
    assert c["rows"] == 5 and c["repeated"] == 1 and c["loans"] == 4
    assert [f["loan_account_number"] for f in c["found"]] == ["RSD0000001"] and c["found"][0]["status"] == "APPROVED"
    assert c["not_found"] == ["NOSUCHLOAN"]
    reasons = {x["loan_account_number"]: x["reason"] for x in c["no_approved"]}
    assert "draft" in reasons["RSD0000002"] and reasons["RSD0000003"] == "No proposal for this loan"

    # pasted instead of a file: newlines, commas, spaces
    pasted = client.post(f"{BASE}/check-pasted", json={"text": "RSD0000001\nrsd0000001, RSD0000002;NOSUCHLOAN \n\n"},
                         headers=maker).json()
    assert pasted["rows"] == 4 and pasted["repeated"] == 1 and pasted["loans"] == 3
    assert [f["loan_account_number"] for f in pasted["found"]] == ["RSD0000001"] and pasted["not_found"] == ["NOSUCHLOAN"]
    assert client.post(f"{BASE}/check-pasted", json={"text": " , \n"}, headers=maker).status_code == 422

    # another branch's maker: the loans are "not found"
    other = client.post(f"{BASE}/check", files=_file(["RSD0000001"]), headers=maker2).json()
    assert other["found"] == [] and other["not_found"] == ["RSD0000001"]

    # a one-column file without a header row works too
    assert client.post(f"{BASE}/check", files=_file(["RSD0000001"], header="RSD0000001"), headers=maker).json()["repeated"] == 1

    detail = client.get(f"{API}/simulations/{sid}", headers=maker).json()
    n_prop, n_exist = len(detail["proposed_schedule"]), len(detail["existing_schedule"])
    body = {"loan_account_numbers": ["RSD0000001", "RSD0000002", "NOSUCHLOAN"]}
    x = client.post(f"{BASE}/download", json=body, headers=maker)
    assert x.status_code == 200 and x.content.startswith(b"PK")
    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["Summary", "Schedules", "Not included"]
    assert wb["Schedules"].max_row == 1 + n_prop
    assert wb["Not included"].max_row == 3

    both = load_workbook(io.BytesIO(client.post(f"{BASE}/download", headers=maker, json={
        **body, "include_existing": True, "layout": "per_loan"}).content))
    assert both.sheetnames[:2] == ["Summary", "RSD0000001"]
    assert both["RSD0000001"].max_row == 2 + n_prop + n_exist      # title row + header + instalments
    assert [c.value for c in both["RSD0000001"][2]][:3] == ["Loan A/c", "Schedule", "Inst. no"]
    assert both["RSD0000001"]["A3"].value == "RSD0000001"

    z = client.post(f"{BASE}/download", headers=maker, json={**body, "format": "zip"})
    assert z.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert names == [f"RSD0000001_{detail['simulation_ref']}.pdf", "not_included.csv"]

    # single loan: proposed schedule only
    one = load_workbook(io.BytesIO(client.get(f"{API}/simulations/{sid}/schedules.xlsx", params={"proposed_only": True},
                                              headers=maker).content))
    assert one.sheetnames == ["Summary", "Rescheduled loan"]
    assert load_workbook(io.BytesIO(client.get(f"{API}/simulations/{sid}/schedules.xlsx", headers=maker).content)
                         ).sheetnames == ["Summary", "Existing loan", "Rescheduled loan"]

    found = client.get(f"{BASE}/loans", params={"q": "RSD00000"}, headers=maker).json()
    assert [l["loan_account_number"] for l in found] == ["RSD0000001"]       # approved proposals only
    assert found[0]["proposals"][0]["simulation_id"] == sid

    # pick from the list of rescheduled / restructured loans: one row per loan, latest approved proposal
    sid2 = _proposal(client, maker, approved, 9)
    _approve(client, sid2, maker, checker, approver)
    lst = client.get(f"{BASE}/approved", params={"q": "RSD00000"}, headers=maker).json()
    assert lst["total"] == 1 and lst["items"][0]["simulation_id"] == sid2
    assert client.get(f"{BASE}/approved", params={"q": "RSD00000", "scheme_type": "RESTRUCTURING"}, headers=maker).json()["total"] == 0
    assert client.get(f"{BASE}/approved", params={"q": "RSD00000", "status": "IMPLEMENTED"}, headers=maker).json()["total"] == 0
    assert client.get(f"{BASE}/approved", params={"q": "RSD00000"}, headers=maker2).json()["total"] == 0
    nums = client.get(f"{BASE}/approved", params={"q": "RSD", "numbers_only": True}, headers=maker).json()
    assert nums["loan_account_numbers"] == ["RSD0000001"]
    # and the download now uses that later approval
    again = client.post(f"{BASE}/check", files=_file(["RSD0000001"]), headers=maker).json()
    assert again["found"][0]["simulation_id"] == sid2

    logs = client.get(f"{API}/audit-logs", params={"action": "SCHEDULES_DOWNLOADED"}, headers=admin).json()["items"]
    assert logs[0]["new"]["format"] == "zip" and logs[0]["new"]["included"] == 1
