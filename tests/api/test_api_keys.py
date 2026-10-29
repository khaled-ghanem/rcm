def test_keys_score_only_the_machine_endpoints(client, token):
    admin, operator = token("admin", "h1"), token("operator", "h1")
    assert client.post("/v1/admin/api-keys", json={"name": "HIS"}, headers=operator).status_code == 403
    made = client.post("/v1/admin/api-keys", json={"name": "HIS"}, headers=admin)
    assert made.status_code == 201
    key = made.json()["key"]
    assert key.startswith("tq_live_") and made.json()["prefix"] == key[:12]
    listed = client.get("/v1/admin/api-keys", headers=admin).json()["keys"]
    assert len(listed) == 1 and "key" not in listed[0] and listed[0]["revoked_at"] is None
    me = client.get("/v1/me", headers={"X-API-Key": key})
    assert me.status_code == 200 and me.json()["tenant_id"] == "h1" and "X-Response-Time-Ms" in me.headers
    found = client.get("/v1/codes/sbs/search", params={"q": "SGPT (ALT)"}, headers={"X-API-Key": key})
    assert found.status_code == 200
    outside = client.get("/v1/claims", headers={"X-API-Key": key})
    assert outside.status_code == 403 and outside.json()["error"]["code"] == "api_key_scope"
    assert client.get("/v1/admin/api-keys", headers={"X-API-Key": key}).status_code == 403  # a key never administers
    assert client.get("/v1/me", headers={"X-API-Key": key + "x"}).status_code == 401
    assert client.delete(f"/v1/admin/api-keys/{listed[0]['id']}", headers=admin).status_code == 204
    assert client.get("/v1/me", headers={"X-API-Key": key}).status_code == 401  # revoked
    assert client.delete("/v1/admin/api-keys/999", headers=admin).status_code == 404
    other = client.get("/v1/admin/api-keys", headers=token("admin", "other")).json()["keys"]
    assert other == []  # tenant-scoped


def test_a_key_scores_a_request(client, token):
    key = client.post("/v1/admin/api-keys", json={"name": "HIS"}, headers=token("admin", "demo")).json()["key"]
    body = {"tenant_id": "demo", "lines": [{"line_id": "1", "request_id": "R1", "request_datetime": "2026-03-01T10:00:00",
                                            "payer": "BUPA", "service_category": "INVESTIGATIONS", "service_code": "X1",
                                            "service_name": "CBC", "quantity": 1, "amount": 40, "icd_codes": []}]}
    r = client.post("/v1/score", json=body, headers={"X-API-Key": key})
    assert r.status_code == 200, r.text
    assert r.json()["lines"][0]["light"] in ("green", "yellow", "red", "grey")
