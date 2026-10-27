from rcm.db.world_models import ORIGIN_SYNTHETIC, PayerSetting

CONTRACT = {
    "payer": "Bupa Arabia - NCCI", "reference": "BUPA-2025", "title": "Bupa agreement", "effective_from": "2025-01-01",
    "terms": {"filing_window_days": 60, "resubmission_window_days": 30},
    "clauses": [{"ref": "5.1", "text_en": "Claims are submitted within 60 days of the date of service."}],
    "prices": [{"service_code": "FMLAB-2019", "service_name": "LIPID PROFILE", "price": 400}],
}


def test_reads_need_operator_and_writes_need_admin(client, token):
    assert client.get("/v1/admin/kb/summary", headers=token("viewer")).status_code == 403
    assert client.get("/v1/admin/kb/summary", headers=token("operator")).status_code == 200
    assert client.put("/v1/admin/kb/payers/BUPA", json={"settings": {"filing_window_days": 30}},
                      headers=token("operator")).status_code == 403
    assert client.post("/v1/admin/kb/contracts", json=CONTRACT, headers=token("operator")).status_code == 403


def test_contract_upload_flow(client, token):
    admin = token("admin")
    r = client.post("/v1/admin/kb/contracts", json=CONTRACT, headers=admin)
    assert r.status_code == 201, r.text
    assert r.json()["payer"] == "BUPA" and r.json()["origin"] == "uploaded" and r.json()["clauses"][0]["topic"] == "submission"
    assert client.post("/v1/admin/kb/contracts", json=CONTRACT, headers=admin).json()["error"]["code"] == "invalid_upload"
    csv = b"service_code,service_name,price,effective_from\nFMLAB-2019,LIPID PROFILE,430,2025-07-01\nFMLAB-7043,HBA1C,120,\n"
    r = client.post("/v1/admin/kb/contracts/BUPA-2025/prices/upload?mode=append", files={"file": ("prices.csv", csv)},
                    headers=admin)
    assert r.status_code == 200 and r.json()["total_rows"] == 3
    bad = client.post("/v1/admin/kb/contracts/BUPA-2025/prices/upload", files={"file": ("p.csv", b"code,amount\nA,1\n")},
                      headers=admin)
    assert bad.status_code == 422 and "missing column" in bad.json()["error"]["message"]
    r = client.post("/v1/admin/kb/contracts/BUPA-2025/clauses", json={"clauses": [{"ref": "4.3", "text_ar": "لا تتطلب الحالات الطارئة موافقة مسبقة"}]},
                    headers=admin)
    assert r.status_code == 200 and r.json()["clauses"][-1]["topic"] == "emergency"
    detail = client.get("/v1/admin/kb/contracts/BUPA-2025", headers=token("operator")).json()
    assert detail["price_rows"] == 3 and len(detail["clauses"]) == 2
    listed = client.get("/v1/admin/kb/contracts", headers=token("operator")).json()["contracts"]
    assert [c["reference"] for c in listed] == ["BUPA-2025"] and listed[0]["price_rows"] == 3
    assert client.get("/v1/admin/kb/contracts", headers=token("operator", tenant="other")).json()["contracts"] == []
    assert client.get("/v1/admin/kb/contracts/BUPA-2025", headers=token("operator", tenant="other")).status_code == 404
    assert client.delete("/v1/admin/kb/contracts/BUPA-2025", headers=admin).status_code == 204
    assert client.get("/v1/admin/kb/contracts/BUPA-2025", headers=admin).status_code == 404


def test_payer_settings(client, token):
    r = client.put("/v1/admin/kb/payers/AL-RAJHI%20TAKAFUL", json={"settings": {"pa_threshold_sar": 400, "filing_window_days": 45}},
                   headers=token("admin"))
    assert r.status_code == 200 and r.json()["payer"] == "AL RAJHI"
    bad = client.put("/v1/admin/kb/payers/BUPA", json={"settings": {"filing_window_days": 99999}}, headers=token("admin"))
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_upload"
    body = client.get("/v1/admin/kb/payers", headers=token("operator")).json()
    assert [p["payer"] for p in body["payers"]] == ["AL RAJHI"] and "filing_window_days" in body["keys"]
    summary = client.get("/v1/admin/kb/summary", headers=token("operator")).json()
    assert summary["payers_with_settings"] == ["AL RAJHI"] and summary["sandbox"] is False


def test_a_sandbox_tenant_refuses_uploads(client, token):
    with client.app.state.sessions() as db:
        db.add(PayerSetting(tenant_id="sandbox", payer="BUPA", settings={}, origin=ORIGIN_SYNTHETIC, updated_by="world"))
        db.commit()
    r = client.post("/v1/admin/kb/contracts", json=CONTRACT, headers=token("admin", tenant="sandbox"))
    assert r.status_code == 409 and r.json()["error"]["code"] == "sandbox_tenant"
    assert client.get("/v1/admin/kb/summary", headers=token("operator", tenant="sandbox")).json()["sandbox"] is True


def test_split_clauses_proposes_without_saving(client, token):
    text = "1.1 Scope\nThis agreement covers outpatient care.\n5.2 Resubmission\nWithin 30 days of the decision.\n"
    r = client.post("/v1/admin/kb/clauses/split", json={"text": text}, headers=token("operator"))
    assert [c["ref"] for c in r.json()["clauses"]] == ["1.1", "5.2"] and r.json()["clauses"][1]["topic"] == "resubmission"
    assert client.get("/v1/admin/kb/contracts", headers=token("operator")).json()["contracts"] == []


def test_regulations_are_seeded_and_a_tenant_can_add_its_own(client, token):
    shared = client.get("/v1/admin/kb/regulations?source=NPHIES-REASONS&limit=500", headers=token("operator")).json()["sections"]
    assert len(shared) == 71 and all(s["shared"] for s in shared)
    hit = client.get("/v1/admin/kb/regulations?q=CommunicationRequest", headers=token("operator")).json()["sections"]
    assert any(s["ref"] == "information-request" for s in hit)
    r = client.post("/v1/admin/kb/regulations", json={"sections": [{"source": "NPHIES-IG", "ref": "x", "text": "y"}]},
                    headers=token("admin"))
    assert r.status_code == 422
    r = client.post("/v1/admin/kb/regulations", json={"sections": [{"source": "medgulf-circular", "ref": "2025-03",
                                                                    "text": "Physiotherapy needs a treatment plan."}]},
                    headers=token("admin"))
    assert r.status_code == 201
    own = client.get("/v1/admin/kb/regulations?source=MEDGULF-CIRCULAR", headers=token("operator")).json()["sections"]
    assert own[0]["shared"] is False


def test_file_uploads_over_one_megabyte_reach_their_route(client, token):
    """The 1 MB body cap is for JSON; a real Excel / CSV file is limited by its own route (50 MB)."""
    big = b"VisitDateTime,CategoryName\n" + b"x,y\n" * 300_000  # about 1.2 MB, not a valid export
    r = client.post("/v1/mapping/check", files={"file": ("big.csv", big)}, headers=token("operator"))
    assert r.status_code != 413 and r.json()["error"]["code"] == "bad_upload"
