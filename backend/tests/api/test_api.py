"""End-to-end API tests: auth, RBAC, loans, uploads, simulation, workflow, documents, reports."""
from decimal import Decimal
from pathlib import Path

import pytest

API = "/api/v1"


def test_nach_end_date_upload_and_template(client, maker):
    import io
    from openpyxl import load_workbook

    template = client.get(f"{API}/uploads/templates/loans", headers=maker)
    assert template.status_code == 200, template.text
    headers = [c.value for c in load_workbook(io.BytesIO(template.content)).active[1]]
    assert headers.index("NACH end date") == headers.index("NACH") + 1

    sample = Path(__file__).resolve().parents[3] / "sample_data/sample_loans_upload.csv"
    content = sample.read_bytes().replace(b"VFL2500101", b"NACHDATE01")
    r = client.post(f"{API}/uploads/loans", files={"file": ("loans.csv", content, "text/csv")}, headers=maker)
    assert r.status_code == 200, r.text
    assert r.json()["valid_rows"] == 1, r.json()["rows"]
    r = client.post(f"{API}/uploads/{r.json()['id']}/process", headers=maker)
    assert r.status_code == 200, r.text
    loan = client.get(f"{API}/loans/{_loan_id(client, maker, 'NACHDATE01')}", headers=maker).json()
    assert loan["nach_end_date"] == "2028-07-05"

    exported = client.get(f"{API}/loans/export", params={"search": "NACHDATE01"}, headers=maker)
    assert exported.status_code == 200, exported.text
    ws = load_workbook(io.BytesIO(exported.content)).active
    columns = [cell.value for cell in ws[1]]
    values = dict(zip(columns, next(ws.iter_rows(min_row=2, values_only=True))))
    assert columns.index("NACH end date") == columns.index("NACH") + 1
    assert values["NACH end date"].date().isoformat() == "2028-07-05"


def _loan_id(client, headers, lan="VFL2400001"):
    r = client.get(f"{API}/loans", params={"search": lan}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["items"][0]["id"]


def _versions(client, headers):
    vs = client.get(f"{API}/schemes/active-versions", headers=headers).json()
    return {v["scheme_type"]: v["id"] for v in vs}


def test_health(client):
    r = client.get(f"{API}/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_login_is_by_email(client):
    from tests.api.test_password_reset import _user, OLD
    _user("email.login@example.com")
    ok = client.post(f"{API}/auth/login", data={"username": "  Email.Login@Example.COM ", "password": OLD})
    assert ok.status_code == 200 and ok.json()["user"]["username"] == "email.login"
    by_name = client.post(f"{API}/auth/login", data={"username": "email.login", "password": OLD})
    assert by_name.status_code == 401 and "email" in by_name.text.lower()        # username is no longer a login ID


def test_admin_cannot_lock_themselves_out(client, admin):
    me = client.get(f"{API}/auth/me", headers=admin).json()
    r = client.patch(f"{API}/users/{me['id']}", headers=admin, json={"is_active": False})
    assert r.status_code == 422 and r.json()["error"]["code"] == "SELF_DEACTIVATION"
    r = client.patch(f"{API}/users/{me['id']}", headers=admin, json={"role_code": "MAKER"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "SELF_DEMOTION"
    assert client.get(f"{API}/auth/me", headers=admin).json()["is_active"] is True


def test_username_made_from_email_when_left_out(client, admin):
    base = {"full_name": "Auto Name", "role_code": "MAKER", "password": "Lrrms@Demo2026", "branch_id": 1}
    first = client.post(f"{API}/users", headers=admin, json={**base, "email": "auto.name@example.com"})
    assert first.status_code == 201, first.text
    assert first.json()["username"] == "auto.name"
    # same part before @ on another domain: a number is added instead of a clash
    second = client.post(f"{API}/users", headers=admin, json={**base, "email": "auto.name@other.example.com"})
    assert second.status_code == 201 and second.json()["username"] == "auto.name2"
    # too short for a username on its own: padded with a number
    short = client.post(f"{API}/users", headers=admin, json={**base, "email": "ab@example.com"})
    assert short.status_code == 201 and short.json()["username"] == "ab2"


def test_user_email_required_and_unique(client, admin):
    base = {"username": "emailtest", "full_name": "Email Test", "role_code": "MAKER", "password": "Lrrms@Demo2026",
            "branch_id": 1}
    assert client.post(f"{API}/users", headers=admin, json=base).status_code == 422                      # missing
    assert client.post(f"{API}/users", headers=admin, json={**base, "email": "not-an-email"}).status_code == 422
    assert client.post(f"{API}/users", headers=admin, json={**base, "email": "MAKER1@example.com"}).status_code == 409
    r = client.post(f"{API}/users", headers=admin, json={**base, "email": " New.User@Example.com "})
    assert r.status_code == 201 and r.json()["email"] == "new.user@example.com"
    clash = client.patch(f"{API}/users/{r.json()['id']}", headers=admin, json={"email": "maker2@example.com"})
    assert clash.status_code == 409


def test_login_failure_and_rbac(client, maker):
    assert client.post(f"{API}/auth/login", data={"username": "maker1@example.com", "password": "wrong"}).status_code == 401
    assert client.get(f"{API}/users", headers=maker).status_code == 403
    assert client.get(f"{API}/loans").status_code == 401


def test_maker_branch_scope(client, maker):
    items = client.get(f"{API}/loans", headers=maker).json()["items"]
    assert items and all(i["branch"]["code"] == "PUN01" for i in items)


def test_loan_validation_and_duplicate(client, maker):
    base = {
        "customer_id": "CUSTT1", "customer_name": "Test Borrower", "mobile_number": "9876500000",
        "loan_account_number": "TESTLAN001", "branch_code": "PUN01", "product_code": "CV",
        "disbursement_date": "2025-01-10", "original_loan_amount": "300000", "original_tenure": 36,
        "interest_rate": "14", "emi_amount": "10254", "first_emi_date": "2025-02-05", "next_due_date": "2027-01-05",
        "maturity_date": "2028-01-05", "principal_outstanding": "130000", "current_dpd": 0, "emis_paid": 23,
        "emis_pending": 13, "data_as_of_date": "2026-12-01",
        "overdue": {"overdue_principal": "0", "overdue_interest": "0", "penal_interest": "0",
                    "bounce_charges": "0", "other_charges": "0"},
    }
    bad = {**base, "maturity_date": "2024-01-01"}
    assert client.post(f"{API}/loans", json=bad, headers=maker).status_code == 422
    wrong_total = {**base, "overdue": {**base["overdue"], "total_overdue": "500"}}
    assert client.post(f"{API}/loans", json=wrong_total, headers=maker).status_code == 422
    r = client.post(f"{API}/loans", json=base, headers=maker)
    assert r.status_code == 201, r.text
    assert client.post(f"{API}/loans", json=base, headers=maker).status_code == 409
    other_branch = {**base, "loan_account_number": "TESTLAN002", "branch_code": "IND01"}
    assert client.post(f"{API}/loans", json=other_branch, headers=maker).status_code == 403


def test_bulk_upload_rowwise_validation(client, maker):
    header = "Loan_No,Customer_Name,Spoke_Branch,Hub_Branch,State,Customer_Id,Contact_Number,Old_New,Loan_Status," \
             "Original_Loan_Amount,First_Disbursement_Date,Emi_Start_Date,Emi_End_Date,Due_Day," \
             "Emi_Receivable_Due_During_Period_No_Of_Emi,Emi_Received_During_The_Period_No_Of_Emi," \
             "Emi_Balance_Outstanding_No_Of_Emi,Last_Payment_Received_Date," \
             "Current_Interest_Rate,Original_Loan_Tenure,Loan_Product,Npa_Flag,Npa Sub Classification,NACH," \
             "Original_Emi_Amount,Loan_Balance,O_S_Principal,O_S_Interest,Loan_Dpd,Data_As_Of_Date"
    good = "UPL0001,Upload One,Wakad,PUN01,,C9001,+91 98765 43210,NEW,ACTIVE,80000,01-06-2025,05-07-2025," \
           "05-06-2027,5,17,16.65,7.35,05-11-2026,18,24,TW,N,STANDARD,Yes,3994,22000,0,0,0,01-12-2026"
    dup = good.replace("Upload One", "Upload Dup")
    no_state = "UPL0003,Bad Row,,Nowhere Hub,,C9003,,NEW,ACTIVE,80000,01-06-2025,05-07-2025,05-06-2027,5,17,17," \
               ",,18,24,TW,N,,,3994,22000,0,0,0,01-12-2026"
    # Hub_Branch given by name (Nashik = NSK01, outside the maker's branch); a new Loan_Product is still created
    new_masters = "UPL0004,New Masters,,Nashik,Maharashtra,,,OLD,ACTIVE,80000,01-06-2025,05-07-2025," \
                  "05-06-2027,5,17,16,8,,18,24,Farm Equipment,N,,N,3994,22000,3994,0,30,01-12-2026"
    bad_date = good.replace("UPL0001", "UPL0005").replace("01-12-2026", "12/31/2026")
    # tenure 24 with 25 EMIs due, and Loan_Balance 0: imported, but flagged on both counts
    no_future = good.replace("UPL0001", "UPL0006").replace(",17,16.65,", ",25,16.65,").replace(",3994,22000,", ",3994,0,")
    content = "\n".join([header, good, dup, no_state, new_masters, bad_date, no_future]).encode()
    r = client.post(f"{API}/uploads/loans", files={"file": ("loans.csv", content, "text/csv")}, headers=maker)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_rows"] == 6 and body["valid_rows"] == 3 and body["error_rows"] == 3, body["rows"]
    flagged_row = body["rows"][5]
    assert flagged_row["valid"] and flagged_row["warnings"] == [
        "Loan_Balance is 0 (no future principal outstanding); the loan cannot be rescheduled or restructured",
        "No future EMIs remain (Original_Loan_Tenure 24 - EMIs due 25); the loan cannot be rescheduled or restructured",
    ], flagged_row
    errors = [e for row in body["rows"] for e in row["errors"]]
    assert any("Duplicate" in e for e in errors) and any("Unknown Hub_Branch 'Nowhere Hub'" in e for e in errors)
    assert any("Data_As_Of_Date" in e and "DD-MM-YYYY" in e for e in errors)
    assert any("New product FARMEQUIPMENT" in n for n in body["rows"][3]["notes"])
    assert not any("branch" in n.lower() for n in body["rows"][3]["notes"])   # branches are never created by a loan upload
    r = client.post(f"{API}/uploads/{body['id']}/process", headers=maker)
    assert r.status_code == 200
    detail = client.get(f"{API}/uploads/{body['id']}", headers=maker).json()
    assert detail["status"] == "COMPLETED" and detail["imported_rows"] == 3, detail["rows"]
    # imported with no future EMIs: flagged on the loan, and the simulator refuses it with the same message
    nf_id = _loan_id(client, maker, "UPL0006")
    nf = client.get(f"{API}/loans/{nf_id}", headers=maker).json()
    assert nf["emis_pending"] == 0 and nf["flags"] == flagged_row["warnings"], nf
    listed = client.get(f"{API}/loans", params={"flagged": True}, headers=maker).json()
    assert [x["loan_account_number"] for x in listed["items"]] == ["UPL0006"]
    v = _versions(client, maker)
    r = client.post(f"{API}/simulations/preview", headers=maker, json={
        "loan_account_id": nf_id, "rescheduling_scheme_version_id": v["RESCHEDULING"],
        "rescheduling": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 12}})
    assert r.status_code == 422 and r.json()["error"]["code"] == "LOAN_NOT_ELIGIBLE", r.text
    r = client.post(f"{API}/simulations/preview", headers=maker, json={
        "loan_account_id": nf_id, "restructuring_scheme_version_id": v["RESTRUCTURING"],
        "restructuring": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 12}})
    assert r.status_code == 422 and r.json()["error"]["code"] == "LOAN_NOT_ELIGIBLE", r.text
    loan = client.get(f"{API}/loans/{_loan_id(client, maker, 'UPL0001')}", headers=maker).json()
    assert loan["next_due_date"] == "2026-12-05" and loan["last_emi_due_date"] == "2026-11-05"
    assert loan["emis_pending"] == 7 and loan["emis_due"] == 17 and loan["mobile_number"] == "9876543210"
    assert loan["spoke_branch"] == "Wakad" and loan["vehicle_condition"] == "NEW" and loan["npa_flag"] == "N"
    assert loan["disbursement_date"] == "2025-06-01" and loan["emi_frequency"] == "MONTHLY"
    assert loan["last_payment_date"] == "2026-11-05"
    assert loan["nach_flag"] == "Y"  # "Yes" in the file is stored as Y
    assert loan["nach_end_date"] is None  # older uploads can omit the optional column
    assert loan["emis_paid"] == 16.65 and loan["emis_balance"] == 7.35  # partial EMI counts are accepted
    branches = client.get(f"{API}/masters/branches", headers=maker).json()
    assert not any("NOWHERE" in b["code"] for b in branches)
    products = client.get(f"{API}/masters/products", headers=maker).json()
    assert any(p["code"] == "FARMEQUIPMENT" for p in products)
    assert client.post(f"{API}/uploads/loans", files={"file": ("x.exe", b"MZ", "application/octet-stream")},
                       headers=maker).status_code == 415
    # Excel export honours the list filters and carries Total POS and the flags
    import io
    from openpyxl import load_workbook
    r = client.get(f"{API}/loans/export", params={"search": "UPL000"}, headers=maker)
    assert r.status_code == 200, r.text
    ws = load_workbook(io.BytesIO(r.content)).active
    head = [c.value for c in ws[1]]
    rows = {row[0]: dict(zip(head, row)) for row in ws.iter_rows(min_row=2, values_only=True)}
    assert set(rows) == {"UPL0001", "UPL0006"}, rows.keys()
    assert head.index("Total POS") == head.index("Loan_Dpd") + 1
    assert rows["UPL0001"]["Total POS"] == 22000 and rows["UPL0001"]["Emi_Received_During_The_Period_No_Of_Emi"] == 16.65
    assert "cannot be rescheduled or restructured" in rows["UPL0006"]["Flags"] and rows["UPL0001"]["Flags"] is None
    assert head.index("NACH") == head.index("Npa Sub Classification") + 1 and rows["UPL0001"]["NACH"] == "Yes"
    assert head.index("NACH end date") == head.index("NACH") + 1
    r = client.get(f"{API}/loans/export", params={"flagged": True}, headers=maker)
    assert [row[0] for row in load_workbook(io.BytesIO(r.content)).active.iter_rows(min_row=2, values_only=True)] == ["UPL0006"]
    # deleting one upload record keeps the imported loans and the other records
    total = client.get(f"{API}/uploads", headers=maker).json()["total"]
    r = client.delete(f"{API}/uploads/{body['id']}", headers=maker)
    assert r.status_code == 200, r.text
    assert client.get(f"{API}/uploads/{body['id']}", headers=maker).status_code == 404
    assert client.get(f"{API}/uploads", headers=maker).json()["total"] == total - 1
    assert client.get(f"{API}/loans/{_loan_id(client, maker, 'UPL0001')}", headers=maker).status_code == 200
    assert client.delete(f"{API}/uploads/{body['id']}", headers=maker).status_code == 404
    # clearing upload history keeps the imported loans
    again = client.post(f"{API}/uploads/loans", files={"file": ("loans.csv", content, "text/csv")}, headers=maker).json()
    r = client.delete(f"{API}/uploads", headers=maker)
    assert r.status_code == 200 and r.json()["deleted"] >= 1, r.text
    assert client.get(f"{API}/uploads", headers=maker).json()["total"] == 0
    assert client.get(f"{API}/uploads/{again['id']}", headers=maker).status_code == 404
    assert client.get(f"{API}/loans/{_loan_id(client, maker, 'UPL0001')}", headers=maker).status_code == 200


def test_preview_three_columns(client, maker):
    v = _versions(client, maker)
    loan_id = _loan_id(client, maker)
    body = {"loan_account_id": loan_id,
            "rescheduling_scheme_version_id": v["RESCHEDULING"],
            "rescheduling": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 12},
            "restructuring_scheme_version_id": v["RESTRUCTURING"],
            "restructuring": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 12}}
    r = client.post(f"{API}/simulations/preview", json=body, headers=maker)
    assert r.status_code == 200, r.text
    d = r.json()
    ex, rs, rt = d["existing"], d["rescheduling"]["proposed"], d["restructuring"]["proposed"]
    assert ex["schedule_basis"] == "ACTUAL_UPLOADED"
    assert Decimal(rs["emi"]) < Decimal(ex["emi"])
    assert rs["overdue_capitalised"] == "0.00"
    assert Decimal(rt["principal_outstanding"]) == Decimal(ex["principal_outstanding"]) + Decimal(rt["overdue_capitalised"])
    assert "interest saving" not in d["rescheduling"]["explanation"].lower()


def test_preview_schedule_export(client, maker):
    """The simulator's (unsaved) schedules download as Excel and PDF."""
    import io

    from openpyxl import load_workbook
    v = _versions(client, maker)
    body = {"loan_account_id": _loan_id(client, maker), "include_schedules": False,
            "rescheduling_scheme_version_id": v["RESCHEDULING"],
            "rescheduling": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 6}}
    r = client.post(f"{API}/simulations/preview/schedules.xlsx", json=body, headers=maker)
    assert r.status_code == 200, r.text
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Summary", "Existing loan", "Rescheduled loan"]
    assert wb["Rescheduled loan"].max_row > 2
    ws = wb["Rescheduled loan"]
    assert [c.value for c in ws[1]][:2] == ["Loan No", "Instalment"]
    assert ws["A2"].value == "VFL2400001" and ws.cell(ws.max_row, 1).value == "Total"
    assert ws.cell(ws.max_row, 5).value.startswith("=SUM(E2:")      # EMI total
    pdf = client.post(f"{API}/simulations/preview/schedules.pdf", json=body, headers=maker)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert client.post(f"{API}/simulations/preview/schedules.csv", json=body, headers=maker).status_code == 422


def test_full_workflow(client, maker, checker, approver, admin, new_loan):
    v = _versions(client, maker)
    loan_id = new_loan(maker)   # implemented below: relief only once per loan
    r = client.post(f"{API}/simulations", headers=maker, json={
        "loan_account_id": loan_id, "scheme_version_id": v["RESTRUCTURING"],
        "params": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 12}})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    act = lambda h, a, **kw: client.post(f"{API}/simulations/{sid}/workflow", headers=h, json={"action": a, **kw})

    assert client.put(f"{API}/simulations/{sid}/explanation", headers=maker,
                      json={"explanation_text": "Edited explanation for the borrower."}).status_code == 200
    assert act(maker, "SUBMIT").status_code == 200
    assert act(maker, "START_REVIEW").status_code == 403
    assert act(checker, "START_REVIEW").status_code == 200
    assert act(approver, "APPROVE").status_code == 422          # checker verification pending
    assert act(checker, "RETURN").status_code == 422            # remarks required
    assert act(checker, "VERIFY").status_code == 200
    assert act(approver, "REJECT").status_code == 422           # remarks required
    r = act(approver, "APPROVE", remarks="OK as per policy")
    assert r.status_code == 200 and r.json()["status"] == "APPROVED"
    assert r.json()["is_locked"] is True
    assert client.put(f"{API}/simulations/{sid}/explanation", headers=maker,
                      json={"explanation_text": "Change after approval attempt"}).status_code == 409
    assert act(maker, "COMMUNICATE").status_code == 200
    # implementation no longer waits for the borrower-signed copy
    assert "IMPLEMENT" in client.get(f"{API}/simulations/{sid}", headers=admin).json()["allowed_actions"]

    up = lambda h, content, name="signed.pdf", **form: client.post(
        f"{API}/simulations/{sid}/signed-acceptances", headers=h, files={"file": (name, content)}, data=form)
    assert up(maker, b"PK\x03\x04 not a pdf", "signed.pdf").status_code == 422      # content, not name, decides
    assert up(maker, b"%PDF-1.4 x", signed_on="2999-01-01").status_code == 422      # future date
    assert up(checker, b"%PDF-1.4 x").status_code == 403                             # checker cannot upload
    r = up(maker, b"%PDF-1.4 signed by borrower", remarks="Signed at branch")
    assert r.status_code == 201, r.text
    docs = r.json()["signed_acceptances"]
    assert len(docs) == 1 and docs[0]["content_type"] == "application/pdf" and docs[0]["remarks"] == "Signed at branch"
    assert up(maker, b"\xff\xd8\xff\xe0 jpeg scan", "scan.jpg").status_code == 201   # re-upload keeps both
    docs = client.get(f"{API}/simulations/{sid}", headers=checker).json()["signed_acceptances"]
    assert [d["file_name"] for d in docs] == ["scan.jpg", "signed.pdf"]               # latest first
    f = client.get(f"{API}/simulations/{sid}/signed-acceptances/{docs[1]['id']}", headers=checker)
    assert f.status_code == 200 and f.content == b"%PDF-1.4 signed by borrower"

    assert act(admin, "IMPLEMENT").status_code == 422           # reference required
    assert act(admin, "IMPLEMENT", implementation_reference="LMS-REF-1").status_code == 200
    assert up(maker, b"%PDF-1.4 late").status_code == 201       # the signed copy may still arrive afterwards

    detail = client.get(f"{API}/simulations/{sid}", headers=maker).json()
    assert [h["action"] for h in detail["workflow"]["history"]] == [
        "SUBMIT", "START_REVIEW", "VERIFY", "APPROVE", "COMMUNICATE", "IMPLEMENT"]
    assert client.get(f"{API}/simulations/{sid}/verify", headers=checker).json()["reproducible"] is True

    pdf = client.get(f"{API}/simulations/{sid}/proposal.pdf", headers=maker)   # not granted to Maker by default
    assert pdf.status_code == 403
    pdf = client.get(f"{API}/simulations/{sid}/proposal.pdf", headers=checker)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    maker_role = next(r for r in client.get(f"{API}/roles", headers=admin).json() if r["code"] == "MAKER")
    grant = client.patch(f"{API}/roles/{maker_role['id']}", headers=admin,
                         json={"permissions": maker_role["permissions"] + ["proposal:generate"]})
    assert grant.status_code == 200, grant.text
    try:
        pdf = client.get(f"{API}/simulations/{sid}/proposal.pdf", headers=maker)
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    finally:
        revoke = client.patch(f"{API}/roles/{maker_role['id']}", headers=admin,
                              json={"permissions": maker_role["permissions"]})
        assert revoke.status_code == 200
    xl = client.get(f"{API}/simulations/{sid}/schedules.xlsx", headers=maker)
    assert xl.status_code == 200 and xl.content.startswith(b"PK")

    rev = client.post(f"{API}/simulations/{sid}/revise", headers=maker,
                      json={"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 6})
    assert rev.status_code == 409  # implemented proposals cannot be revised


def test_maker_can_withdraw_until_review_starts(client, maker, checker):
    v = _versions(client, maker)
    r = client.post(f"{API}/simulations", headers=maker, json={
        "loan_account_id": _loan_id(client, maker), "scheme_version_id": v["RESCHEDULING"],
        "params": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 6}})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    act = lambda h, a, **kw: client.post(f"{API}/simulations/{sid}/workflow", headers=h, json={"action": a, **kw})
    allowed = lambda h: client.get(f"{API}/simulations/{sid}", headers=h).json()["allowed_actions"]

    assert act(maker, "WITHDRAW").status_code == 409             # nothing submitted yet
    assert act(maker, "SUBMIT").status_code == 200
    assert "WITHDRAW" in allowed(maker) and "WITHDRAW" not in allowed(checker)
    assert act(checker, "WITHDRAW").status_code == 403           # only the maker
    r = act(maker, "WITHDRAW")
    assert r.status_code == 200 and r.json()["status"] == "DRAFT"
    assert r.json()["workflow"]["submitted_at"] is None

    assert act(maker, "SUBMIT").status_code == 200
    assert act(checker, "START_REVIEW").status_code == 200
    assert act(maker, "WITHDRAW").status_code == 409             # review has started


def test_scheme_versions_immutable(client, admin, maker):
    schemes = client.get(f"{API}/schemes", headers=admin).json()
    s = next(x for x in schemes if x["scheme_type"] == "RESCHEDULING")
    active = next(v for v in s["versions"] if v["status"] == "ACTIVE")
    cfg = {**active["config"], "max_additional_tenure": 18}
    assert client.put(f"{API}/schemes/versions/{active['id']}", headers=admin,
                      json={"config": cfg, "change_note": "try edit"}).status_code == 409
    r = client.post(f"{API}/schemes/{s['id']}/versions", headers=admin, json={"config": cfg, "change_note": "Tighter"})
    assert r.status_code == 201
    bad = {**cfg, "eligible_components": ["OVERDUE_INTEREST"]}
    assert client.put(f"{API}/schemes/versions/{r.json()['id']}", headers=admin,
                      json={"config": bad, "change_note": "x"}).status_code == 422
    assert client.post(f"{API}/schemes/{s['id']}/versions", headers=maker,
                       json={"config": cfg, "change_note": "nope"}).status_code == 403


def test_reports_and_dashboard(client, checker, maker):
    assert client.get(f"{API}/dashboard", headers=checker).json()["kpis"]["current"]["cases"] >= 1
    for code in ("RESTRUCTURING_REGISTER", "BRANCH_PERFORMANCE", "BORROWER_BENEFIT"):
        r = client.get(f"{API}/reports/{code}", headers=checker)
        assert r.status_code == 200, r.text
    r = client.get(f"{API}/reports/APPROVED_CASES/export", params={"fmt": "xlsx"}, headers=checker)
    assert r.status_code == 200 and r.content.startswith(b"PK")
    assert client.get(f"{API}/reports/APPROVED_CASES/export", headers=maker).status_code == 403


def test_user_with_several_branches(client, admin, new_loan):
    """A branch user can cover additional branches: they see and maintain the loans of all of them, no others."""
    br = {b["code"]: b["id"] for b in client.get(f"{API}/masters/branches", headers=admin).json()}
    home, extra, other = "PUN01", *[c for c in br if c != "PUN01"][:2]
    pw = "Lrrms@Demo2026"
    base = {"username": "multibr", "full_name": "Multi Branch", "email": "multibr@example.com", "password": pw,
            "role_code": "MAKER"}
    r = client.post(f"{API}/users", headers=admin, json={**base, "additional_branch_ids": [br[extra]]})
    assert r.json()["error"]["code"] == "BRANCH_REQUIRED"   # still needs a home branch
    r = client.post(f"{API}/users", headers=admin, json={**base, "branch_id": br[home],
                                                         "additional_branch_ids": [br[home], br[extra]]})
    assert r.status_code == 201, r.text
    assert [b["code"] for b in r.json()["additional_branches"]] == [extra]   # home branch not repeated
    uid = r.json()["id"]
    tok = client.post(f"{API}/auth/login", data={"username": "multibr@example.com", "password": pw}).json()["access_token"]
    me = {"Authorization": f"Bearer {tok}"}
    assert client.post(f"{API}/auth/change-password", headers=me,
                       json={"current_password": pw, "new_password": "Lrrms@Demo2026x"}).status_code == 200

    at_extra = new_loan(admin, branch_code=extra)
    at_other = new_loan(admin, branch_code=other)
    assert client.get(f"{API}/loans/{at_extra}", headers=me).status_code == 200
    assert client.get(f"{API}/loans/{at_other}", headers=me).status_code == 404
    listed = {x["id"] for x in client.get(f"{API}/loans", headers=me, params={"search": "NEWLAN", "page_size": 200}).json()["items"]}
    assert at_extra in listed and at_other not in listed
    # narrowing to one of their branches works; another branch's id cannot widen the scope
    only_extra = client.get(f"{API}/loans", headers=me, params={"search": "NEWLAN", "branch_ids": str(br[extra])}).json()["items"]
    assert {x["branch"]["code"] for x in only_extra} == {extra}
    assert client.get(f"{API}/loans", headers=me, params={"branch_ids": str(br[other])}).json()["total"] == 0
    assert new_loan(me, branch_code=extra)   # may maintain loans of an additional branch
    with pytest.raises(AssertionError, match="BRANCH_SCOPE"):   # but not of a branch they don't cover
        new_loan(me, branch_code=other)

    patch = lambda body: client.patch(f"{API}/users/{uid}", headers=admin, json=body)
    assert patch({"full_name": "Multi Branch 2"}).json()["additional_branches"][0]["code"] == extra   # left out: kept
    r = patch({"role_code": "CHECKER", "branch_id": None, "additional_branch_ids": [br[extra]]})
    assert r.json()["error"]["code"] == "HOME_BRANCH_REQUIRED"
    r = patch({"role_code": "CHECKER", "branch_id": None})   # to head office: additional branches cleared
    assert r.status_code == 200 and r.json()["branch"] is None and r.json()["additional_branches"] == []


def test_user_location_head_office_or_branch(client, admin):
    """A user works at head office (no branch) or at a branch; a branch-restricted role (Maker) needs its branch."""
    base = {"username": "loctest", "full_name": "Location Test", "email": "loctest@example.com", "password": "Lrrms@Demo2026"}
    r = client.post(f"{API}/users", headers=admin, json={**base, "role_code": "MAKER"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "BRANCH_REQUIRED"
    r = client.post(f"{API}/users", headers=admin, json={**base, "role_code": "CHECKER", "branch_id": 1})
    assert r.status_code == 201 and r.json()["branch"]["id"] == 1
    uid = r.json()["id"]
    # Holds proposal:generate, so the branch user can download the proposal PDF.
    tok = client.post(f"{API}/auth/login", data={"username": base["email"], "password": base["password"]}).json()["access_token"]
    me = {"Authorization": f"Bearer {tok}"}
    assert client.post(f"{API}/auth/change-password", headers=me,
                       json={"current_password": base["password"], "new_password": "Lrrms@Demo2026x"}).status_code == 200
    pdf = client.get(f"{API}/simulations/0/proposal.pdf", headers=me)
    assert pdf.status_code == 404  # passed permission check; this proposal does not exist
    patch = lambda body: client.patch(f"{API}/users/{uid}", headers=admin, json=body)
    assert patch({"full_name": "Location Test 2"}).json()["branch"]["id"] == 1        # left out: unchanged
    assert patch({"branch_id": None}).json()["branch"] is None                         # moved to head office
    assert patch({"role_code": "MAKER"}).json()["error"]["code"] == "BRANCH_REQUIRED"  # Maker needs a branch
    r = patch({"role_code": "MAKER", "branch_id": 1})
    assert r.status_code == 200 and r.json()["role"]["code"] == "MAKER" and r.json()["branch"]["id"] == 1
