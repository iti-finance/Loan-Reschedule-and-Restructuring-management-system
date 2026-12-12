"""Scheme master details (name, description) are editable; code, type and active rules are not."""
API = "/api/v1"


def test_edit_scheme_details(client, admin, maker):
    sc = client.get(f"{API}/schemes", headers=admin).json()[0]
    body = {"name": "Renamed scheme", "description": "Updated description"}

    assert client.put(f"{API}/schemes/{sc['id']}", headers=maker, json=body).status_code == 403
    assert client.put(f"{API}/schemes/{sc['id']}", headers=admin, json={"name": "x"}).status_code == 422
    assert client.put(f"{API}/schemes/999999", headers=admin, json=body).status_code == 404

    r = client.put(f"{API}/schemes/{sc['id']}", headers=admin, json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["name"] == "Renamed scheme" and out["description"] == "Updated description"
    assert out["code"] == sc["code"] and out["scheme_type"] == sc["scheme_type"]
    assert [v["config"] for v in out["versions"]] == [v["config"] for v in sc["versions"]]

    logs = client.get(f"{API}/audit-logs", params={"entity_type": "scheme", "entity_id": str(sc["id"])},
                      headers=admin).json()["items"]
    assert any(x["action"] == "SCHEME_UPDATED" for x in logs)
