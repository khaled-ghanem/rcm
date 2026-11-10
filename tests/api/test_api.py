import logging

from fastapi.testclient import TestClient
from sqlalchemy import select

from rcm.api.app import create_app
from rcm.config.settings import secret_value
from rcm.db.models import ALLOWED_COLUMNS, ScoredLine


def body(tenant="demo", n=2, complaint=None):
    return {"tenant_id": tenant, "lines": [
        {"line_id": f"L{i}", "request_id": "R1", "request_datetime": "2025-05-03T10:00:00", "payer": "BUPA ARABIA - NCCI",
         "service_category": "Investigations", "service_code": "FMLAB-2023", "quantity": 1, "amount": 67.25,
         "chief_complaint": complaint} for i in range(n)]}


def test_health_and_ready(client):
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/readyz").status_code == 200


def test_ready_503_without_model(settings):
    settings.registry_dir = settings.registry_dir / "missing"
    c = TestClient(create_app(settings), raise_server_exceptions=False)
    assert c.get("/readyz").status_code == 503
    assert c.get("/healthz").status_code == 200
    assert c.post("/v1/dev/token").status_code in (404, 405)


def test_score_happy_path_and_storage(client, token):
    r = client.post("/v1/score", json=body(), headers=token())
    assert r.status_code == 200
    data = r.json()
    assert [ln["line_id"] for ln in data["lines"]] == ["L0", "L1"] and data["model"]["version"]
    with client.app.state.sessions() as db:
        rows = db.scalars(select(ScoredLine)).all()
    assert len(rows) == 2 and all(len(r.line_hash) == 64 and r.line_hash != "L0" for r in rows)


def test_auth_errors(client, token):
    assert client.post("/v1/score", json=body()).status_code == 401
    assert client.post("/v1/score", json=body(), headers=token(exp=-5)).status_code == 401
    assert client.post("/v1/score", json=body(), headers=token("viewer")).status_code == 403
    assert client.post("/v1/score", json=body(tenant="other"), headers=token()).status_code == 403
    assert client.post("/v1/admin/reload", headers=token("operator")).status_code == 403
    assert client.get("/v1/me", headers={"Authorization": "Bearer junk"}).status_code == 401


def test_validation_error_does_not_echo_values(client, token):
    payload = body(complaint="SECRET_COMPLAINT")
    payload["lines"][0]["amount"] = -5
    r = client.post("/v1/score", json=payload, headers=token())
    assert r.status_code == 422 and "SECRET_COMPLAINT" not in r.text
    assert r.json()["error"]["code"] == "validation_error"


def test_oversized_body_413(client, token):
    r = client.post("/v1/score", content=b"x" * 1_100_000, headers={**token(), "content-type": "application/json"})
    assert r.status_code == 413


def test_rate_limit(client, token):
    client.app.state.score_limiter.limit = 2
    codes = [client.post("/v1/score", json=body(n=1), headers=token()).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_models_me_and_reload(client, token):
    assert client.get("/v1/models", headers=token("viewer")).json()["rules"]
    assert client.get("/v1/me", headers=token("viewer")).json()["tenant_id"] == "demo"
    assert client.post("/v1/admin/reload", headers=token("admin")).status_code == 200


def test_failed_reload_keeps_old_model(client, token):
    version = client.app.state.service.model_info.version
    client.app.state.service.alias = "bad"
    assert client.post("/v1/admin/reload", headers=token("admin")).status_code == 500
    client.app.state.service.alias = "latest"
    assert client.app.state.service.model_info.version == version


def test_logs_never_contain_bodies(client, token, caplog):
    with caplog.at_level(logging.DEBUG):
        client.post("/v1/score", json=body(complaint="SECRET_COMPLAINT"), headers=token())
    assert "SECRET_COMPLAINT" not in caplog.text


def test_request_id_and_headers(client):
    r = client.get("/healthz", headers={"X-Request-ID": "abc"})
    assert r.headers["X-Request-ID"] == "abc" and r.headers["X-Content-Type-Options"] == "nosniff"


def test_scored_lines_columns_are_allow_listed():
    assert {c.name for c in ScoredLine.__table__.columns} == ALLOWED_COLUMNS["scored_lines"]


def test_audit_failure_does_not_break_scoring(client, token, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr("rcm.api.app._store", boom)
    assert client.post("/v1/score", json=body(n=1), headers=token()).status_code == 200


def test_unknown_route(client):
    assert client.get("/nope").status_code == 404


def test_json_safe():
    from rcm.api.app import json_safe

    assert json_safe({"a": [float("nan"), 1.0, float("inf")]}) == {"a": [None, 1.0, None]}


def test_arabic_response(client, token):
    r = client.post("/v1/score?lang=ar", json=body(n=1), headers=token())
    data = r.json()
    assert r.status_code == 200 and data["lang"] == "ar"
    assert data["lines"][0]["explanation"]["footer"].startswith("للاسترشاد")
    assert client.post("/v1/score?lang=fr", json=body(n=1), headers=token()).status_code == 422


def novel_body(payer="BRAND NEW PAYER", tenant="demo"):
    return {"tenant_id": tenant, "lines": [{
        "line_id": "L1", "request_id": "R1", "request_datetime": "2025-05-03T10:00:00", "payer": payer,
        "service_category": "Investigations", "service_code": "FMLAB-2023", "service_name": "CREATININE ( SERUM )",
        "quantity": 1, "amount": 67.25,
    }]}


def test_response_carries_data_notes_with_suggestions_field(client, token):
    r = client.post("/v1/score", json=novel_body(), headers=token())
    note = r.json()["lines"][0]["data_notes"][0]
    assert note["code"] == "unseen_payer" and note["field"] == "payer" and note["value"] == "BRAND NEW PAYER"
    assert isinstance(note["suggestions"], list)


def test_review_queue_collects_unseen_names_per_tenant(client, token, service, settings):
    from rcm.db.review import record_unseen

    service.novelty_sink = lambda tenant, counts: record_unseen(client.app.state.sessions, tenant, counts)
    for _ in range(2):
        client.post("/v1/score", json=novel_body(), headers=token())
    client.post("/v1/score", json=novel_body(payer="ANOTHER NEW", tenant="other"), headers=token(tenant="other"))
    names = client.get("/v1/review/names", headers=token()).json()["names"]
    assert [(n["field"], n["name"], n["lines"]) for n in names] == [("payer", "BRAND NEW PAYER", 2)]
    assert client.get("/v1/review/names", headers=token("viewer")).status_code == 403
    assert client.get("/v1/review/names").status_code in (401, 403)


def test_review_queue_limit_is_bounded(client, token):
    assert client.get("/v1/review/names?limit=0", headers=token()).status_code == 200
    assert client.get("/v1/review/names?limit=100000", headers=token()).status_code == 200


def test_me_lists_the_tenants_products(client, token):
    from rcm.db.models import Tenant

    all_products = ["recovery", "prior_auth", "claims", "documentation", "insights"]
    assert client.get("/v1/me", headers=token("viewer")).json()["products"] == all_products
    with client.app.state.sessions() as db:
        tenant = db.get(Tenant, "demo") or Tenant(id="demo", name="Demo hospital")
        tenant.config_json = {"products": ["claims", "unknown"]}
        db.merge(tenant)
        db.commit()
    me = client.get("/v1/me", headers=token("viewer")).json()
    assert me["products"] == ["recovery", "claims"] and me["tenant_name"]  # recovery was part of claims


def test_a_second_call_sees_the_same_patients_earlier_request(client, token):
    from datetime import date

    from rcm.db.member_history import MemberHistory
    from rcm.db.models import MemberEvent

    service = client.app.state.service
    service.member_history = MemberHistory(client.app.state.sessions, "s" * 32)
    today = date.today().isoformat()

    def call(request_id: str, patient: str = "MRN-778812"):
        payload = body(n=1)
        payload["lines"][0].update(request_id=request_id, patient_id=patient, request_datetime=f"{today}T10:00:00")
        return client.post("/v1/score", json=payload, headers=token()).json()["lines"][0]

    try:
        first, second = call("REQ-1"), call("REQ-2")
        again = call("REQ-2")
        stranger = call("REQ-3", patient="MRN-1")
        fired = lambda line: {r["id"] for r in line["rules_fired"]}  # noqa: E731
        assert "AD-REPEAT-SAME-DAY" not in fired(first)
        assert "AD-REPEAT-SAME-DAY" in fired(second) and "AD-REPEAT-SAME-DAY" in fired(again)
        assert "AD-REPEAT-SAME-DAY" not in fired(stranger)
        with client.app.state.sessions() as db:
            stored = db.scalars(select(MemberEvent)).all()
        assert len(stored) == 3 and all("778812" not in e.member_key for e in stored)
    finally:
        service.member_history = None


def test_admins_see_and_delete_the_member_history(client, token):
    from datetime import date

    from rcm.db.models import MemberEvent

    with client.app.state.sessions() as db:
        db.add_all([MemberEvent(tenant_id="demo", member_key=f"p:{i}", key_source="patient_id", service_key="CBC",
                                event_date=date.today(), request_hash=f"r{i}") for i in range(3)]
                   + [MemberEvent(tenant_id="other", member_key="p:x", key_source="pseudo", service_key="CBC",
                                  event_date=date.today(), request_hash="r")])
        db.commit()
    assert client.get("/v1/admin/member-history", headers=token("operator")).status_code == 403
    summary = client.get("/v1/admin/member-history", headers=token("admin")).json()
    assert summary["rows"] == 3 and summary["members"] == 3 and summary["keep_days"] == 120
    assert client.delete("/v1/admin/member-history", headers=token("admin")).json() == {"deleted": 3}
    with client.app.state.sessions() as db:
        assert [e.tenant_id for e in db.scalars(select(MemberEvent))] == ["other"]  # only this tenant's rows


def test_prediction_audit_links_patient_rights_without_storing_the_raw_identifier(client, token, settings):
    from rcm.platform.privacy.subjects import keys

    payload = body(n=1)
    payload["lines"][0]["patient_id"] = " SYNTHETIC-LINK-MRN "
    response = client.post("/v1/score", json=payload, headers=token())
    assert response.status_code == 200
    with client.app.state.sessions() as db:
        stored = db.scalar(select(ScoredLine))
        _, expected = keys("SYNTHETIC-LINK-MRN", "demo", secret_value(settings.hash_secret))
        assert stored.member_key == expected
        assert "SYNTHETIC-LINK-MRN" not in str({c.name: getattr(stored, c.name) for c in stored.__table__.columns})
