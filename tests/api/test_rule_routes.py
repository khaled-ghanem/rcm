import pytest
from fastapi.testclient import TestClient

from rcm.api.app import create_app
from rcm.config import Settings
from rcm.data.claims_parser import save_clean

NEW_RULE = {
    "id": "BE-BIG-QUANTITY", "title": "Very large quantity", "title_ar": "كمية كبيرة جداً", "family": "BE", "action": "soft",
    "message": "Check the quantity.", "message_ar": "راجع الكمية.",
    "when": {"all": [{"field": "request_qty", "op": "gte", "value": 3}]},
}


@pytest.fixture()
def rules_client(tmp_path, service, clean_synth):
    history = save_clean(clean_synth, str(tmp_path / "history.parquet"))
    settings = Settings(_env_file=None, env="test", database_url=f"sqlite:///{tmp_path / 'r.db'}", jwt_secret="s" * 32,
                        hash_secret="h" * 32, translate_names=False, history_path=history, data_dir=tmp_path)
    return TestClient(create_app(settings, service), raise_server_exceptions=False)


def score_body(quantity, tenant="demo"):
    return {"tenant_id": tenant, "lines": [{
        "line_id": "L1", "request_id": "R1", "request_datetime": "2025-05-03T10:00:00", "payer": "BUPA ARABIA - NCCI",
        "service_category": "Investigations", "service_code": "FMLAB-2023", "service_name": "CREATININE ( SERUM )",
        "quantity": quantity, "amount": 67.25,
    }]}


def fired_ids(client, token, quantity, tenant="demo"):
    out = client.post("/v1/score", json=score_body(quantity, tenant), headers=token("operator", tenant))
    assert out.status_code == 200, out.text
    return [r["id"] for r in out.json()["lines"][0]["rules_fired"]]


def test_shipped_rules_are_seeded_per_tenant(rules_client, token):
    rows = {r["key"]: r for r in rules_client.get("/v1/admin/rules", headers=token("operator")).json()["rules"]}
    assert rows["AD-DUP-SERVICE-IN-REQUEST"]["status"] == "active" and rows["SE-NO-CLINICAL-DOCUMENTATION"]["status"] == "paused"
    assert rows["AD-ICD-FORMAT-INVALID"]["pack"] == "national"
    national = rules_client.get("/v1/admin/rules", params={"pack": "national"}, headers=token("operator")).json()["rules"]
    assert national and all(r["pack"] == "national" for r in national)
    meta = rules_client.get("/v1/admin/rules/meta", headers=token("operator")).json()
    assert "request_qty" in meta["fields"] and "approved_amount" not in meta["fields"] and "gte" in meta["operators"]


def test_only_admins_change_rules(rules_client, token):
    assert rules_client.post("/v1/admin/rules", json={"definition": NEW_RULE}, headers=token("operator")).status_code == 403
    assert rules_client.get("/v1/admin/rules", headers=token("viewer")).status_code == 403


def test_create_measure_approve_activate_then_score(rules_client, token):
    admin = token("admin")
    created = rules_client.post("/v1/admin/rules", json={"definition": NEW_RULE}, headers=admin)
    assert created.status_code == 201 and created.json()["status"] == "draft"
    assert "BE-BIG-QUANTITY" not in fired_ids(rules_client, token, 5)  # a draft never fires
    started = rules_client.post("/v1/admin/rules/BE-BIG-QUANTITY/versions/1/measure", headers=admin)
    assert started.status_code == 202 and started.json()["measure_state"] == "running"
    detail = rules_client.get("/v1/admin/rules/BE-BIG-QUANTITY", headers=token("operator")).json()
    version = detail["versions"][0]
    assert version["status"] == "measured" and version["measure_state"] == "done", version
    stats = version["stats"]
    assert stats["history"]["lines"] > 0 and {"warning", "note", "current"} <= set(stats["simulation"])
    assert stats["verdict"] in {"never_fires", "redundant", "note_only", "warning_ok", "hard_eligible"}
    assert rules_client.post("/v1/admin/rules/BE-BIG-QUANTITY/versions/1/approve", headers=admin).status_code == 200
    activated = rules_client.post("/v1/admin/rules/BE-BIG-QUANTITY/versions/1/activate", json={"note": "agreed"}, headers=admin)
    assert activated.json()["status"] == "active"
    assert "BE-BIG-QUANTITY" in fired_ids(rules_client, token, 5) and "BE-BIG-QUANTITY" not in fired_ids(rules_client, token, 1)
    assert "BE-BIG-QUANTITY" not in fired_ids(rules_client, token, 5, tenant="other")  # another tenant's rules are its own
    rules_client.post("/v1/admin/rules/BE-BIG-QUANTITY/versions/1/pause", headers=admin)
    assert "BE-BIG-QUANTITY" not in fired_ids(rules_client, token, 5)
    events = [e["action"] for e in rules_client.get("/v1/admin/rules/BE-BIG-QUANTITY", headers=admin).json()["events"]]
    assert events[:4] == ["pause", "activate", "approve", "measured"]


def test_lifecycle_and_validation_errors(rules_client, token):
    admin = token("admin")
    bad_field = {**NEW_RULE, "id": "BE-BAD", "when": {"all": [{"field": "no_such_column", "op": "is_true"}]}}
    assert rules_client.post("/v1/admin/rules", json={"definition": bad_field}, headers=admin).json()["error"]["code"] == "invalid_rule"
    leaky = {**NEW_RULE, "id": "BE-LEAK", "when": {"all": [{"field": "approved_amount", "op": "gt", "value": 0}]}}
    assert rules_client.post("/v1/admin/rules", json={"definition": leaky}, headers=admin).status_code == 422
    wrong_family = {**NEW_RULE, "id": "AD-BIG"}
    assert rules_client.post("/v1/admin/rules", json={"definition": wrong_family}, headers=admin).status_code == 422
    rules_client.post("/v1/admin/rules", json={"definition": NEW_RULE}, headers=admin)
    refused = rules_client.post("/v1/admin/rules/BE-BIG-QUANTITY/versions/1/activate", headers=admin)
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "lifecycle"
    assert rules_client.post("/v1/admin/rules/BE-NOPE/versions/1/pause", headers=admin).status_code == 404
    mismatch = rules_client.put("/v1/admin/rules/BE-BIG-QUANTITY/draft", json={"definition": {**NEW_RULE, "id": "BE-OTHER"}}, headers=admin)
    assert mismatch.status_code == 422


def test_editing_an_active_rule_keeps_it_serving(rules_client, token):
    admin = token("admin")
    current = rules_client.get("/v1/admin/rules/AD-DUP-SERVICE-IN-REQUEST", headers=admin).json()["versions"][0]["definition"]
    edited = {k: v for k, v in current.items() if k not in ("pack", "source") and v is not None}
    edited["title"] = "Repeated service (edited)"
    out = rules_client.put("/v1/admin/rules/AD-DUP-SERVICE-IN-REQUEST/draft", json={"definition": edited}, headers=admin).json()
    assert [v["status"] for v in out["versions"]] == ["active", "draft"] and out["serving_version"] == 1


def test_measurement_without_history_fails_with_a_reason(client, token):
    admin = token("admin")
    client.post("/v1/admin/rules", json={"definition": NEW_RULE}, headers=admin)
    client.post("/v1/admin/rules/BE-BIG-QUANTITY/versions/1/measure", headers=admin)
    version = client.get("/v1/admin/rules/BE-BIG-QUANTITY", headers=admin).json()["versions"][0]
    assert version["measure_state"] == "failed" and "history" in version["measure_error"].lower() and version["status"] == "draft"
