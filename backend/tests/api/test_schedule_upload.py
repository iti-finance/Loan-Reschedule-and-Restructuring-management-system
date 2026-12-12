"""Bulk repayment schedule upload (LMS extract: Loan No, Instl Date, Instl No, Instl Amount, Prin Comp, Int Comp,
Bill Flag)."""
API = "/api/v1"

HEADER = "Loan No,Instl Date,Instl No,Instl Amount,Prin Comp,Int Comp,Bill Flag"


def _create_loan(client, headers, lan):
    body = {
        "customer_id": f"C-{lan}", "customer_name": "Schedule Borrower", "loan_account_number": lan,
        "branch_code": "PUN01", "product_code": "CV", "disbursement_date": "2026-07-01",
        "original_loan_amount": "40000", "original_tenure": 7, "interest_rate": "12", "emi_amount": "8900",
        "first_emi_date": "2026-09-05", "next_due_date": "2027-01-05", "maturity_date": "2027-03-05",
        "principal_outstanding": "26000", "current_dpd": 0, "emis_paid": 4, "emis_pending": 3,
        "data_as_of_date": "2026-12-01",
    }
    r = client.post(f"{API}/loans", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_bulk_schedule_upload(client, maker):
    loan_id = _create_loan(client, maker, "SCHLAN001")
    _create_loan(client, maker, "SCHLAN002")
    clean = [  # 4 billed (one a moratorium: EMI 0, interest added to principal) + 3 future closing to zero
        "SCHLAN001,05/09/2026,1,8900,8500,400,Y",
        "SCHLAN001,05/10/2026,2,8900,8585,315,Y",
        "SCHLAN001,05/11/2026,3,0,-230,230,Y",
        "SCHLAN001,05/12/2026,4,8900,8670,230,Y",
        "SCHLAN001,05/01/2027,5,8900,8600,300,N",
        "SCHLAN001,05/02/2027,6,8900,8660,240,N",
        "SCHLAN001,05/03/2027,7,8900,8740,160,N",
    ]
    flagged = [  # instalment 3 missing; future principal and count differ from the loan
        "SCHLAN002,05/09/2026,1,8900,8500,400,Y",
        "SCHLAN002,05/10/2026,2,8900,8585,315,Y",
        "SCHLAN002,05/01/2027,4,8900,8600,300,N",
    ]
    bad = ["NOPE001,05/01/2027,1,8900,8600,300,X"]
    content = "\n".join([HEADER, *clean, *flagged, *bad]).encode()
    r = client.post(f"{API}/uploads/schedules", files={"file": ("schedule.csv", content, "text/csv")}, headers=maker)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["upload_type"] == "SCHEDULE"
    assert body["total_rows"] == 3 and body["valid_rows"] == 2 and body["error_rows"] == 1, body["rows"]
    res = {x["loan_account_number"]: x for x in body["rows"]}
    assert res["SCHLAN001"]["row_range"] == "2–8" and res["SCHLAN001"]["action"] == "CREATE"
    assert res["SCHLAN001"]["warnings"] == [], res["SCHLAN001"]
    assert "7 instalments: 4 billed (Y), 3 future (N)" in res["SCHLAN001"]["notes"]
    w = " | ".join(res["SCHLAN002"]["warnings"])
    assert res["SCHLAN002"]["valid"] and "missing 3" in w and "differs from the loan's Loan_Balance" in w
    assert "1 future instalments (Bill Flag N) but the loan has 3 future EMIs" in w
    errs = " | ".join(res["NOPE001"]["errors"])
    assert "not found in LRMS" in errs and "Bill Flag: 'X' must be Y or N" in errs

    assert client.post(f"{API}/uploads/{body['id']}/process", headers=maker).status_code == 200
    detail = client.get(f"{API}/uploads/{body['id']}", headers=maker).json()
    assert detail["status"] == "COMPLETED" and detail["imported_rows"] == 2, detail["rows"]

    sched = client.get(f"{API}/loans/{loan_id}/schedule", headers=maker).json()
    rows = sched["rows"]
    assert [r["status"] for r in rows] == ["BILLED"] * 4 + ["FUTURE"] * 3
    assert rows[2]["emi"] == "0.00" and rows[2]["principal_component"] == "-230.00"
    # opening/closing derived from the end of the schedule: future principal opens at the loan balance
    assert rows[4]["opening_principal"] == "26000.00" and rows[-1]["closing_principal"] == "0.00"
    assert sched["validation_notes"] == []
    assert client.get(f"{API}/loans/{loan_id}", headers=maker).json()["has_actual_schedule"] is True

    # uploading again replaces the schedule
    r = client.post(f"{API}/uploads/schedules", files={"file": ("again.csv", "\n".join([HEADER, *clean]).encode(),
                                                                   "text/csv")}, headers=maker)
    again = r.json()["rows"][0]
    assert again["action"] == "REPLACE" and "Existing schedule of 7 instalments will be replaced" in again["notes"]

    # history is kept per upload type
    sched_hist = client.get(f"{API}/uploads", params={"upload_type": "SCHEDULE"}, headers=maker).json()
    assert sched_hist["items"] and all(h["upload_type"] == "SCHEDULE" for h in sched_hist["items"])
    loan_hist = client.get(f"{API}/uploads", params={"upload_type": "LOANS"}, headers=maker).json()
    assert all(h["upload_type"] == "LOANS" for h in loan_hist["items"])
    assert client.get(f"{API}/uploads/templates/schedules", headers=maker).status_code == 200


def _upload_one(client, headers, loan_id, text, name="schedule.csv"):
    return client.post(f"{API}/loans/{loan_id}/schedule/upload",
                       files={"file": (name, text.encode(), "text/csv")}, headers=headers)


def test_loan_page_schedule_upload_lms_layout(client, maker):
    """The loan page's 'Upload schedule' accepts the LMS extract layout (as in the bulk upload)."""
    loan_id = _create_loan(client, maker, "ONESCH001")
    _create_loan(client, maker, "ONESCH002")
    rows = ["05/09/2026,1,8900,8500,400,Y", "05/10/2026,2,8900,8585,315,Y", "05/11/2026,3,0,-230,230,Y",
            "05/12/2026,4,8900,8670,230,Y", "05/01/2027,5,8900,8600,300,N", "05/02/2027,6,8900,8660,240,N",
            "05/03/2027,7,8900,8740,160,N"]

    r = _upload_one(client, maker, loan_id, "\n".join([HEADER, *[f"ONESCH001,{x}" for x in rows]]))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rows"] == 7 and body["warnings"] == [] and "7 instalments: 4 billed (Y), 3 future (N)" in body["notes"]
    sched = client.get(f"{API}/loans/{loan_id}/schedule", headers=maker).json()
    assert [x["status"] for x in sched["rows"]] == ["BILLED"] * 4 + ["FUTURE"] * 3
    assert sched["rows"][4]["opening_principal"] == "26000.00"

    # Loan No column may be left out; data checks come back as warnings and the schedule is still saved
    no_lan = "Instl Date,Instl No,Instl Amount,Prin Comp,Int Comp,Bill Flag\n" + "\n".join(rows[:-1])
    r = _upload_one(client, maker, loan_id, no_lan)
    assert r.status_code == 200, r.text
    assert any("2 future instalments" in w for w in r.json()["warnings"]), r.json()
    assert len(client.get(f"{API}/loans/{loan_id}/schedule", headers=maker).json()["rows"]) == 6

    # another loan's rows are refused, and so are invalid rows; the saved schedule is unchanged
    r = _upload_one(client, maker, loan_id, "\n".join([HEADER, f"ONESCH001,{rows[0]}", f"ONESCH002,{rows[1]}"]))
    assert r.status_code == 422 and r.json()["error"]["code"] == "OTHER_LOANS_IN_FILE", r.text
    r = _upload_one(client, maker, loan_id, "\n".join([HEADER, "ONESCH001,05/09/2026,1,8900,8500,400,X"]))
    assert r.status_code == 422 and "Bill Flag: 'X' must be Y or N" in r.json()["error"]["message"], r.text
    assert len(client.get(f"{API}/loans/{loan_id}/schedule", headers=maker).json()["rows"]) == 6

    # the older internal layout still works
    legacy = "instalment_no,due_date,opening_principal,emi,principal_component,interest_component,closing_principal,status\n" \
             "1,2027-01-05,26000,8900,8600,300,17400,FUTURE"
    r = _upload_one(client, maker, loan_id, legacy)
    assert r.status_code == 200 and r.json()["rows"] == 1, r.text


def test_bulk_schedule_missing_columns(client, maker):
    r = client.post(f"{API}/uploads/schedules", files={"file": ("s.csv", b"Loan No,Instl No\nX,1", "text/csv")},
                    headers=maker)
    assert r.status_code == 422 and "Instl Date" in r.json()["error"]["message"]
