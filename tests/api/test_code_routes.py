from rcm.config.settings import secret_value


def test_search_validate_and_review_queue(client, token):
    viewer, operator = token("viewer", "h1"), token("operator", "h1")
    found = client.get("/v1/codes/sbs/search", params={"q": "SGPT (ALT)", "category": "INVESTIGATIONS"}, headers=viewer).json()
    assert found["candidates"][0]["code"] == "73050-36-00"
    assert client.get("/v1/codes/sbs/909010370?on=2026-03-01", headers=viewer).json()["status"] == "active"
    assert client.get("/v1/codes/sbs/90901-03-79?on=2026-03-01", headers=viewer).json()["status"] == "not_active"
    items = [{"internal_code": "LAB-1", "internal_name": "SGPT (ALT)", "category": "INVESTIGATIONS", "lines": 10}]
    assert client.post("/v1/codes/mappings/suggest", json={"items": items}, headers=viewer).status_code == 403
    r = client.post("/v1/codes/mappings/suggest", json={"items": items}, headers=operator)
    assert r.status_code == 200 and r.json() == {"suggested": 1, "unmatched": 0, "kept": 0, "drugs": 0}
    drugs = [{"internal_code": "P09METF", "internal_name": "METFORMIN 500MG TAB X 30", "category": "PHARMACY"}]
    assert client.post("/v1/codes/mappings/suggest", json={"items": drugs}, headers=operator).json()["drugs"] == 1
    assert client.post("/v1/codes/mappings/suggest", json={}, headers=operator).json()["error"]["code"] == "invalid_mapping"
    listed = client.get("/v1/codes/mappings", headers=viewer).json()
    assert listed["total"] == 1 and listed["by_status"] == {"suggested": 1}
    bad = client.put("/v1/codes/mappings/LAB-1", json={"status": "confirmed", "codes": ["12345-67-89"]}, headers=operator)
    assert bad.status_code == 422
    ok = client.put("/v1/codes/mappings/LAB-1", json={"status": "confirmed", "codes": ["73050-36-00"]}, headers=operator)
    assert ok.status_code == 200 and ok.json()["status"] == "confirmed"
    assert client.put("/v1/codes/mappings/NOPE", json={"status": "rejected"}, headers=operator).status_code == 404


def test_the_claim_check_validates_sbs_codes(client, token, settings):
    from rcm.claims.service import ClaimsService

    client.app.state.claims = ClaimsService(client.app.state.sessions, None, secret_value(settings.hash_secret))
    viewer = token("viewer", "h1")
    claim = {"payer": "BUPA", "service_date": "2026-03-01", "submitted_on": "2026-03-02",
             "items": [{"service_code": "INT-1", "service_name": "MRI LUMBAR SPINE WITHOUT CONTRAST", "quantity": 1,
                        "unit_price": 900, "sbs_code": "90901-03-79"},
                       {"service_code": "INT-2", "service_name": "MRI LUMBAR SPINE WITHOUT CONTRAST", "quantity": 1,
                        "unit_price": 900, "sbs_code": "90901-00-10"},
                       {"service_code": "INT-3", "service_name": "SGPT (ALT)", "quantity": 1, "unit_price": 20}]}
    report = client.post("/v1/claims/check", json=claim, headers=viewer).json()
    retired, wrong, unknown = report["items"]
    sbs_problem = next(p for p in retired["problems"] if p["code"] == "NPHIES-VALIDATION")
    assert retired["blocking"] and "90901-03-70" in sbs_problem["text_en"]  # the nearest active sibling is offered
    assert wrong["facts"]["sbs_best"] == "90901-03-70" and "CODING" in {p["code"] for p in wrong["problems"]}
    assert unknown["facts"]["sbs_code"] is None and "sbs_unknown" in {n["key"] for n in report["notes"]}
    # a confirmed mapping gives the internal code its SBS code
    operator = token("operator", "h1")
    client.post("/v1/codes/mappings/suggest", json={"items": [{"internal_code": "INT-3", "internal_name": "SGPT (ALT)"}]},
                headers=operator)
    client.put("/v1/codes/mappings/INT-3", json={"status": "confirmed", "codes": ["73050-36-00"]}, headers=operator)
    again = client.post("/v1/claims/check", json=claim, headers=viewer).json()["items"][2]
    assert again["facts"]["sbs_code"] == "73050-36-00" and again["facts"]["sbs_status"] == "active"
