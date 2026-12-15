"""Loan Accounts: Loan_Dpd bucket filter and the per-tab counts."""
API = "/api/v1"


def test_dpd_bucket_filter(client, admin):
    every = client.get(f"{API}/loans", params={"page_size": 200}, headers=admin).json()["items"]
    buckets = {"0": (0, 0), "1-30": (1, 30), "31-60": (31, 60), "61-90": (61, 90), "90+": (91, 10 ** 6)}
    seen = 0
    for b, (lo, hi) in buckets.items():
        r = client.get(f"{API}/loans", params={"dpd": b, "page_size": 200}, headers=admin)
        assert r.status_code == 200
        items = r.json()["items"]
        assert all(lo <= x["current_dpd"] <= hi for x in items)
        seen += r.json()["total"]
    assert seen == client.get(f"{API}/loans", headers=admin).json()["total"]  # buckets cover every loan once
    assert len(every) > 0
    assert client.get(f"{API}/loans", params={"dpd": "7-9"}, headers=admin).status_code == 422


def test_customer_loan_count(client, admin):
    """Each row carries how many active loans its Customer_Id has; it matches the list itself."""
    from collections import Counter
    items, page = [], 1
    while True:
        body = client.get(f"{API}/loans", params={"page": page, "page_size": 200}, headers=admin).json()
        items += body["items"]
        if len(items) >= body["total"]:
            break
        page += 1
    per_customer = Counter(x["customer_id"] for x in items)
    assert all(x["customer_loan_count"] == per_customer[x["customer_id"]] for x in items)
    # only the list computes it; the single-loan view leaves it empty
    assert client.get(f"{API}/loans/{items[0]['id']}", headers=admin).json()["customer_loan_count"] is None


def test_customer_loan_count_with_second_loan(client, admin):
    """A second loan for the same Customer_Id raises the count on both rows."""
    first = client.get(f"{API}/loans", params={"page_size": 1}, headers=admin).json()["items"][0]
    one = client.get(f"{API}/loans/{first['id']}", headers=admin).json()
    before = first["customer_loan_count"]
    payload = _clone_payload(one, "CNT-TEST-0001")
    r = client.post(f"{API}/loans", json=payload, headers=admin)
    assert r.status_code == 201, r.text
    rows = client.get(f"{API}/loans", params={"search": one["customer_id"], "page_size": 200}, headers=admin).json()["items"]
    assert {x["customer_loan_count"] for x in rows if x["customer_id"] == one["customer_id"]} == {before + 1}


def _clone_payload(loan: dict, lan: str) -> dict:
    """LoanIn body copied from a LoanOut, under a new Loan_No."""
    keep = ("customer_id", "customer_name", "mobile_number", "vehicle_registration_number", "vehicle_condition",
            "manufacturer", "loan_status", "original_loan_amount", "disbursement_date", "first_emi_date",
            "maturity_date", "due_day", "emis_due", "emis_paid", "emis_balance", "last_payment_date", "interest_rate",
            "original_tenure", "npa_flag", "npa_sub_class", "nach_flag", "emi_amount", "principal_outstanding",
            "emis_pending", "next_due_date", "current_dpd", "data_as_of_date", "spoke_branch", "repayment_frequency",
            "interest_method")
    body = {k: loan[k] for k in keep if k in loan}
    body.update(loan_account_number=lan, branch_code=loan["branch"]["code"], product_code=loan["product"]["code"],
                overdue_components=[{"component_code": o["component_code"], "amount": o["amount"]}
                                    for o in loan["overdue_components"]])
    return body


def test_several_branches(client, admin):
    total = lambda **p: client.get(f"{API}/loans", params=p, headers=admin).json()["total"]
    per = {b["id"]: total(branch_id=b["id"]) for b in client.get(f"{API}/masters/branches", headers=admin).json()}
    two = [b for b, n in per.items() if n][:2]
    assert len(two) == 2
    ids = ",".join(map(str, two))
    assert total(branch_ids=ids) == per[two[0]] + per[two[1]]
    counts = client.get(f"{API}/loans/counts", params={"branch_ids": ids}, headers=admin).json()
    assert counts["ALL"] == per[two[0]] + per[two[1]]
    assert client.get(f"{API}/loans", params={"branch_ids": "1,x"}, headers=admin).status_code == 422


def test_sort_columns(client, admin):
    def items(sort):
        r = client.get(f"{API}/loans", params={"sort": sort, "page_size": 200}, headers=admin)
        assert r.status_code == 200, r.text
        return r.json()["items"]

    def pos(x):
        od = next((float(o["amount"]) for o in x["overdue_components"] if o["component_code"] == "OVERDUE_PRINCIPAL"), 0)
        return round(float(x["principal_outstanding"]) + od, 2)

    for sort, key in (("dpd", lambda x: x["current_dpd"]), ("total_pos", pos),
                      ("customer_loans", lambda x: x["customer_loan_count"]), ("emi", lambda x: float(x["emi_amount"]))):
        up, down = [key(x) for x in items(sort)], [key(x) for x in items(f"-{sort}")]
        assert up == sorted(up) and down == sorted(down, reverse=True), sort
    assert client.get(f"{API}/loans", params={"sort": "branch"}, headers=admin).status_code == 422


def test_tab_counts_match_lists(client, admin):
    counts = client.get(f"{API}/loans/counts", headers=admin).json()
    assert set(counts) == {"ALL", "PENDING", "IN_PROGRESS", "RESCHEDULED", "RESTRUCTURED", "FLAGGED"}
    assert counts["ALL"] == client.get(f"{API}/loans", headers=admin).json()["total"]
    for tab in ("PENDING", "IN_PROGRESS", "RESCHEDULED", "RESTRUCTURED"):
        assert counts[tab] == client.get(f"{API}/loans", params={"restructure": tab}, headers=admin).json()["total"]
    assert counts["FLAGGED"] == client.get(f"{API}/loans", params={"flagged": True}, headers=admin).json()["total"]
    # other filters apply to the counts too
    some = client.get(f"{API}/loans/counts", params={"dpd": "90+"}, headers=admin).json()
    assert some["ALL"] == client.get(f"{API}/loans", params={"dpd": "90+"}, headers=admin).json()["total"]
