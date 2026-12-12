"""Reduced EMI period end-to-end: scheme config -> preview -> saved proposal."""
API = "/api/v1"


def test_reduced_emi_period_preview_and_save(client, admin):
    r = client.post(f"{API}/schemes", headers=admin, json={
        "code": "STEP_EMI_T", "name": "Step EMI test", "scheme_type": "RESCHEDULING", "change_note": "test",
        "config": {"allow_reduced_emi": True, "max_reduced_emi_months": 6, "max_additional_tenure": 24}})
    assert r.status_code == 201, r.text
    vid = r.json()["versions"][0]["id"]
    assert client.post(f"{API}/schemes/versions/{vid}/activate", headers=admin).status_code == 200

    loan = client.get(f"{API}/loans", params={"search": "VFL2400002"}, headers=admin).json()["items"][0]
    reduced = str(round(float(loan["emi_amount"]) * 0.6))
    params = {"tenure_mode": "REDUCED_EMI_PERIOD", "reduced_emi": reduced, "reduced_emi_months": 3}

    r = client.post(f"{API}/simulations/preview", headers=admin, json={
        "loan_account_id": loan["id"], "rescheduling_scheme_version_id": vid, "rescheduling": params})
    assert r.status_code == 200, r.text
    p = r.json()["rescheduling"]["proposed"]
    assert p["reduced_emi_months"] == 3 and p["emi_after_period"] is not None
    assert [row["emi"] for row in p["schedule"][:3]] == [f"{float(reduced):.2f}"] * 3
    assert p["schedule"][3]["emi"] == p["emi_after_period"]

    # over the scheme maximum of 6 months -> blocking violation
    r = client.post(f"{API}/simulations/preview", headers=admin, json={
        "loan_account_id": loan["id"], "rescheduling_scheme_version_id": vid,
        "rescheduling": {**params, "reduced_emi_months": 9}})
    codes = {v["code"] for v in r.json()["rescheduling"]["proposed"]["violations"]}
    assert "REDUCED_PERIOD_ABOVE_MAX" in codes

    r = client.post(f"{API}/simulations", headers=admin, json={
        "loan_account_id": loan["id"], "scheme_version_id": vid, "params": params})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    d = client.get(f"{API}/simulations/{sid}", headers=admin).json()
    assert d["proposed"]["emi_after_period"] == p["emi_after_period"]
    v = client.get(f"{API}/simulations/{sid}/verify", headers=admin)
    assert v.status_code == 200 and v.json()["reproducible"] is True, v.text


def test_reduced_emi_period_after_moratorium(client, admin):
    r = client.post(f"{API}/schemes", headers=admin, json={
        "code": "MORA_STEP_T", "name": "Moratorium + step EMI test", "scheme_type": "RESCHEDULING", "change_note": "test",
        "config": {"allow_reduced_emi": True, "allow_moratorium": True, "max_moratorium_months": 3,
                   "max_additional_tenure": 36}})
    assert r.status_code == 201, r.text
    vid = r.json()["versions"][0]["id"]
    assert client.post(f"{API}/schemes/versions/{vid}/activate", headers=admin).status_code == 200

    loan = client.get(f"{API}/loans", params={"search": "VFL2400002"}, headers=admin).json()["items"][0]
    reduced = str(round(float(loan["emi_amount"]) * 0.6))
    params = {"tenure_mode": "REDUCED_EMI_PERIOD", "reduced_emi": reduced, "reduced_emi_months": 3,
              "moratorium_months": 2}
    r = client.post(f"{API}/simulations/preview", headers=admin, json={
        "loan_account_id": loan["id"], "rescheduling_scheme_version_id": vid, "rescheduling": params})
    assert r.status_code == 200, r.text
    p = r.json()["rescheduling"]["proposed"]
    assert p["pre_moratorium_months"] == 2 and p["reduced_emi_months"] == 3
    assert [row["emi"] for row in p["schedule"][:5]] == ["0.00"] * 2 + [f"{float(reduced):.2f}"] * 3
    assert p["schedule"][5]["emi"] == p["emi_after_period"]

    # EMI after the period: recalculated keeps the current maturity; custom uses the EMI entered
    r = client.post(f"{API}/simulations/preview", headers=admin, json={
        "loan_account_id": loan["id"], "rescheduling_scheme_version_id": vid,
        "rescheduling": {**params, "emi_after_basis": "RECALCULATED"}})
    assert r.status_code == 200, r.text
    rec = r.json()["rescheduling"]
    assert rec["comparison"]["additional_tenure"] == 2     # only the 2 moratorium months
    assert rec["proposed"]["inputs"]["emi_after_basis"] == "RECALCULATED"
    custom = str(round(float(loan["emi_amount"]) * 1.2))
    r = client.post(f"{API}/simulations/preview", headers=admin, json={
        "loan_account_id": loan["id"], "rescheduling_scheme_version_id": vid,
        "rescheduling": {**params, "emi_after_basis": "CUSTOM", "proposed_emi": custom}})
    assert r.status_code == 200, r.text
    assert r.json()["rescheduling"]["proposed"]["emi_after_period"] == f"{float(custom):.2f}"

    # a reduced EMI below the interest is refused, naming the field, the panel and the minimum
    r = client.post(f"{API}/simulations/preview", headers=admin, json={
        "loan_account_id": loan["id"], "rescheduling_scheme_version_id": vid,
        "rescheduling": {**params, "reduced_emi": "1"}})
    assert r.status_code == 422, r.text
    err = r.json()["error"]
    assert err["code"] == "REDUCED_EMI_TOO_LOW"
    assert err["details"]["field"] == "reduced_emi" and err["details"]["scheme"] == "rescheduling"
    assert float(err["details"]["minimum"]) > 1

    r = client.post(f"{API}/simulations", headers=admin, json={
        "loan_account_id": loan["id"], "scheme_version_id": vid, "params": params})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    assert client.get(f"{API}/simulations/{sid}/verify", headers=admin).json()["reproducible"] is True
    pdf = client.get(f"{API}/simulations/{sid}/proposal.pdf", headers=admin)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF"), pdf.text[:300]
