"""Moratorium end-to-end: scheme config -> preview -> saved proposal -> PDF."""
API = "/api/v1"


def test_moratorium_preview_and_save(client, admin):
    r = client.post(f"{API}/schemes", headers=admin, json={
        "code": "MORA_T", "name": "Moratorium test", "scheme_type": "RESCHEDULING", "change_note": "test",
        "config": {"allow_moratorium": True, "max_moratorium_months": 6, "moratorium_interest": "CAPITALISE",
                   "max_additional_tenure": 24}})
    assert r.status_code == 201, r.text
    vid = r.json()["versions"][0]["id"]
    assert client.post(f"{API}/schemes/versions/{vid}/activate", headers=admin).status_code == 200

    loan = client.get(f"{API}/loans", params={"search": "VFL2400002"}, headers=admin).json()["items"][0]
    params = {"tenure_mode": "MORATORIUM", "moratorium_months": 3, "additional_tenure": 6}
    r = client.post(f"{API}/simulations/preview", headers=admin, json={
        "loan_account_id": loan["id"], "rescheduling_scheme_version_id": vid, "rescheduling": params})
    assert r.status_code == 200, r.text
    p = r.json()["rescheduling"]["proposed"]
    assert p["moratorium_months"] == 3 and p["moratorium_interest"] == "CAPITALISE"
    assert [row["emi"] for row in p["schedule"][:3]] == ["0.00"] * 3
    assert p["schedule"][3]["emi"] == p["emi_after_period"]
    assert not [v for v in p["violations"] if v["severity"] == "ERROR"], p["violations"]

    r = client.post(f"{API}/simulations/preview", headers=admin, json={
        "loan_account_id": loan["id"], "rescheduling_scheme_version_id": vid,
        "rescheduling": {**params, "moratorium_months": 9}})
    assert "MORATORIUM_ABOVE_MAX" in {v["code"] for v in r.json()["rescheduling"]["proposed"]["violations"]}

    # a scheme config cannot pick an unsupported interest treatment
    bad = client.post(f"{API}/schemes", headers=admin, json={
        "code": "MORA_BAD", "name": "Moratorium bad", "scheme_type": "RESCHEDULING", "change_note": "test",
        "config": {"allow_moratorium": True, "moratorium_interest": "WAIVE"}})
    assert bad.status_code == 422

    r = client.post(f"{API}/simulations", headers=admin, json={
        "loan_account_id": loan["id"], "scheme_version_id": vid, "params": params})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    v = client.get(f"{API}/simulations/{sid}/verify", headers=admin)
    assert v.status_code == 200 and v.json()["reproducible"] is True, v.text
    pdf = client.get(f"{API}/simulations/{sid}/proposal.pdf", headers=admin)
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF", pdf.text[:300]
