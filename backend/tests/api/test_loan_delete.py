"""Deleting loan accounts: permission, proposal rules, and fresh reuse of a deleted loan number."""
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models import LoanAccount, Simulation
from tests.api.test_schedule_upload import _create_loan

API = "/api/v1"


def _sim(client, headers, loan_id):
    vs = {v["scheme_type"]: v["id"] for v in client.get(f"{API}/schemes/active-versions", headers=headers).json()}
    r = client.post(f"{API}/simulations", headers=headers, json={
        "loan_account_id": loan_id, "scheme_version_id": vs["RESCHEDULING"],
        "params": {"tenure_mode": "ADDITIONAL_TENURE", "additional_tenure": 6}})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_delete_needs_permission(client, maker, admin):
    loan_id = _create_loan(client, maker, "DELLAN001")
    assert client.delete(f"{API}/loans/{loan_id}", headers=maker).status_code == 403  # makers lack loan:delete
    assert client.delete(f"{API}/loans/{loan_id}", headers=admin).status_code == 200
    assert client.delete(f"{API}/loans/{loan_id}", headers=admin).status_code == 404  # already gone


def test_delete_blocked_by_proposal_in_progress(client, maker, admin):
    loan_id = _create_loan(client, maker, "DELLAN002")
    sid = _sim(client, maker, loan_id)
    r = client.post(f"{API}/simulations/{sid}/workflow", headers=maker, json={"action": "SUBMIT"})
    assert r.status_code == 200, r.text
    r = client.delete(f"{API}/loans/{loan_id}", headers=admin)
    assert r.status_code == 409 and r.json()["error"]["code"] == "LOAN_IN_USE", r.text
    assert client.get(f"{API}/loans/{loan_id}", headers=maker).status_code == 200


def test_bulk_delete_deletes_what_it_can(client, maker, admin):
    free = [_create_loan(client, maker, f"BULKDEL00{i}") for i in (1, 2)]
    busy = _create_loan(client, maker, "BULKDEL003")
    sid = _sim(client, maker, busy)
    assert client.post(f"{API}/simulations/{sid}/workflow", headers=maker, json={"action": "SUBMIT"}).status_code == 200
    draft_loan = _create_loan(client, maker, "BULKDEL004")
    _sim(client, maker, draft_loan)

    payload = {"ids": [*free, busy, draft_loan, free[0], 99999999]}  # includes a duplicate and an unknown id
    assert client.post(f"{API}/loans/bulk-delete", json=payload, headers=maker).status_code == 403
    r = client.post(f"{API}/loans/bulk-delete", json=payload, headers=admin)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["deleted"] == ["BULKDEL001", "BULKDEL002", "BULKDEL004"]
    assert body["draft_simulations_deleted"] == 1
    reasons = {k["id"]: k for k in body["skipped"]}
    assert set(reasons) == {busy, 99999999}
    assert reasons[busy]["loan_account_number"] == "BULKDEL003" and "in progress" in reasons[busy]["reason"]
    assert reasons[99999999]["loan_account_number"] is None
    left = client.get(f"{API}/loans", params={"search": "BULKDEL"}, headers=admin).json()["items"]
    assert [x["loan_account_number"] for x in left] == ["BULKDEL003"]
    assert client.post(f"{API}/loans/bulk-delete", json={"ids": []}, headers=admin).status_code == 422


def test_bulk_delete_all_matching_filters(client, maker, admin):
    for i in (1, 2, 3):
        _create_loan(client, maker, f"FILTDEL00{i}")
    busy = _create_loan(client, maker, "FILTDEL004")
    sid = _sim(client, maker, busy)
    assert client.post(f"{API}/simulations/{sid}/workflow", headers=maker, json={"action": "SUBMIT"}).status_code == 200
    keep = _create_loan(client, maker, "OTHERLAN01")  # does not match the search
    filters = {"search": "FILTDEL"}

    # the count shown to the user must still match, otherwise nothing is deleted
    r = client.post(f"{API}/loans/bulk-delete", json={"filters": filters, "expected_total": 3}, headers=admin)
    assert r.status_code == 409 and r.json()["error"]["code"] == "LIST_CHANGED", r.text
    assert client.get(f"{API}/loans", params=filters, headers=admin).json()["total"] == 4
    # filters need expected_total; ids and filters cannot be mixed
    assert client.post(f"{API}/loans/bulk-delete", json={"filters": filters}, headers=admin).status_code == 422
    assert client.post(f"{API}/loans/bulk-delete", json={"filters": filters, "expected_total": 4, "ids": [keep]},
                       headers=admin).status_code == 422

    r = client.post(f"{API}/loans/bulk-delete", json={"filters": filters, "expected_total": 4}, headers=admin)
    assert r.status_code == 200, r.text
    body = r.json()
    assert sorted(body["deleted"]) == ["FILTDEL001", "FILTDEL002", "FILTDEL003"]
    assert [k["loan_account_number"] for k in body["skipped"]] == ["FILTDEL004"]
    assert client.get(f"{API}/loans/{keep}", headers=admin).status_code == 200


def test_delete_removes_drafts_and_recreate_starts_fresh(client, maker, admin):
    loan_id = _create_loan(client, maker, "DELLAN003")
    sid = _sim(client, maker, loan_id)
    r = client.delete(f"{API}/loans/{loan_id}", headers=admin)
    assert r.status_code == 200, r.text
    assert len(r.json()["draft_simulations_deleted"]) == 1
    assert client.get(f"{API}/loans/{loan_id}", headers=maker).status_code == 404
    assert client.get(f"{API}/loans", params={"search": "DELLAN003"}, headers=maker).json()["total"] == 0
    sims = client.get(f"{API}/simulations", params={"loan_account_id": loan_id}, headers=maker).json()["items"]
    assert sid not in [s["id"] for s in sims]
    logs = client.get(f"{API}/audit-logs", params={"action": "LOAN_DELETED", "entity_id": str(loan_id)}, headers=admin)
    assert logs.status_code == 200 and "DELLAN003" in logs.text, logs.text
    new_id = _create_loan(client, maker, "DELLAN003")
    assert new_id != loan_id
    assert client.get(f"{API}/loans/{loan_id}", headers=maker).status_code == 404
    fresh = client.get(f"{API}/loans/{new_id}", headers=maker).json()
    assert fresh["restructure_status"] == "NORMAL"
    assert not fresh["has_actual_schedule"]
    with SessionLocal() as db:
        old = db.get(LoanAccount, loan_id)
        assert old.is_deleted and old.loan_account_number == "DELLAN003"
        assert db.get(Simulation, sid).loan_account_id == loan_id
        assert db.scalar(select(LoanAccount.id).where(LoanAccount.loan_account_number == "DELLAN003",
                                                      LoanAccount.is_deleted.is_(False))) == new_id


def test_upload_after_delete_creates_new_loan(client, maker, admin):
    old_id = _create_loan(client, maker, "DELLANUPLOAD")
    assert client.delete(f"{API}/loans/{old_id}", headers=admin).status_code == 200
    header = ("Loan_No,Customer_Name,Hub_Branch,Original_Loan_Amount,First_Disbursement_Date,"
              "Emi_Start_Date,Emi_End_Date,Emi_Receivable_Due_During_Period_No_Of_Emi,"
              "Emi_Received_During_The_Period_No_Of_Emi,Current_Interest_Rate,Original_Loan_Tenure,"
              "Loan_Product,Original_Emi_Amount,Loan_Balance,O_S_Principal,O_S_Interest,Loan_Dpd,Data_As_Of_Date")
    row = ("DELLANUPLOAD,New Borrower,PUN01,80000,01-06-2025,05-07-2025,05-06-2027,"
           "17,16,18,24,CV,3994,22000,0,0,0,01-12-2026")
    content = f"{header}\n{row}\n".encode()
    r = client.post(f"{API}/uploads/loans", files={"file": ("loan.csv", content, "text/csv")}, headers=maker)
    assert r.status_code == 200 and r.json()["valid_rows"] == 1, r.text
    upload_id = r.json()["id"]
    assert client.post(f"{API}/uploads/{upload_id}/process", headers=maker).status_code == 200
    listing = client.get(f"{API}/loans", params={"search": "DELLANUPLOAD"}, headers=maker).json()
    assert listing["total"] == 1
    fresh = listing["items"][0]
    assert fresh["id"] != old_id and fresh["restructure_status"] == "NORMAL"
    assert fresh["customer_name"] == "New Borrower"
    with SessionLocal() as db:
        assert db.get(LoanAccount, old_id).is_deleted


def test_implemented_status_stays_with_deleted_record(client, maker, admin):
    old_id = _create_loan(client, maker, "DELLANFINISHED")
    old_sim_id = _sim(client, maker, old_id)
    with SessionLocal.begin() as db:
        db.get(Simulation, old_sim_id).status = "IMPLEMENTED"
    assert client.delete(f"{API}/loans/{old_id}", headers=admin).status_code == 200
    new_id = _create_loan(client, maker, "DELLANFINISHED")
    assert new_id != old_id
    fresh = client.get(f"{API}/loans/{new_id}", headers=maker).json()
    assert fresh["restructure_status"] == "NORMAL" and fresh["restructure_ref"] is None
    assert _sim(client, maker, new_id) != old_sim_id
    with SessionLocal() as db:
        assert db.get(Simulation, old_sim_id).loan_account_id == old_id
