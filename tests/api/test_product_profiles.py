"""Independent products must enforce their boundary on the server and survive without unrelated model services."""

import hashlib
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from rcm.api.app import create_app
from rcm.api.grants import password_print
from rcm.api.security import create_token
from rcm.config import Settings
from rcm.config.settings import secret_value
from rcm.db.models import ApiKey, PlatformSetting, Subscription, Tenant, UserAccount
from rcm.platform.metering.models import UsagePlan
from rcm.platform.operations import entitlements
from rcm.platform.privacy.models import DataPolicy
from rcm.subscriptions.access import clear_cache


@pytest.fixture()
def product_app(settings, monkeypatch):
    def unavailable(*args, **kwargs):
        raise AssertionError("An unrelated service was started")

    monkeypatch.setattr("rcm.api.app.BookingService.from_settings", unavailable)
    monkeypatch.setattr("rcm.api.app.DictationService", unavailable)
    monkeypatch.setattr("rcm.api.app.llm_clients", unavailable)

    def make(profile):
        clear_cache()
        config = settings.model_copy(update={"product_profile": profile, "registry_dir": settings.data_dir / "no-models",
                                            "support_email": "support@example.test"})
        app = create_app(config)
        with app.state.sessions.begin() as db:
            for name, role in (("operator", "operator"), ("admin", "admin")):
                db.add(UserAccount(tenant_id="hospital", username=name, display_name=name, role=role,
                                   password_hash="unusable-test-password", created_by="test"))
        return app

    yield make
    clear_cache()


def headers(app):
    with app.state.sessions() as db:
        from sqlalchemy import select
        row = db.scalar(select(UserAccount).where(UserAccount.username == "operator"))
        stamp = password_print(row) if row else None
    return {"Authorization": "Bearer " + create_token(secret_value(app.state.settings.jwt_secret), "operator", "hospital", "operator",
                                                       session_stamp=stamp)}


def test_recovery_runs_without_prediction_models_or_marketing_services(product_app, monkeypatch):
    def no_prediction(*args, **kwargs):
        pytest.fail("Recovery tried to load a prior-authorization model")

    monkeypatch.setattr("rcm.api.app.ScoringService", no_prediction)
    app = product_app("recovery")
    with TestClient(app) as client:
        assert client.get("/readyz").json() == {"status": "ready"}
        assert app.state.service is None
        assert app.state.claims.model is None
        assert hasattr(app.state, "triage")
        assert not hasattr(app.state, "booking")
        assert not hasattr(app.state, "dictation")
        assert client.get("/v1/claims", headers=headers(app)).status_code == 200
        assert client.get("/v1/claims").status_code == 401
        me = client.get("/v1/me", headers=headers(app)).json()
        assert me["products"] == ["recovery"]
        assert set(me["service_roles"]) == {"recovery"}
        assert {s["service"] for s in me["subscriptions"]} == {"recovery"}
        admin = {"Authorization": "Bearer " + create_token(secret_value(app.state.settings.jwt_secret), "admin", "hospital", "admin",
            session_stamp=password_print(UserAccount(password_hash="unusable-test-password")))}
        subscription = client.get("/v1/admin/subscription", headers=admin).json()
        assert {s["service"] for s in subscription["services"]} == {"recovery"}
        assert client.put("/v1/admin/subscription/claims/sites", headers=admin,
                          json={"site_ids": []}).status_code == 403
        assert client.get("/v1/site").json()["support_email"] == "support@example.test"
        assert client.get("/v1/site").json()["booking"]["open"] is False
        assert client.get("/v1/auth/options").json() == {"demo": False}
        for url in ("/v1/score", "/v1/claims/check", "/v1/dictation/process", "/v1/auth/demo", "/v1/batches",
                    "/v1/dev/token", "/v1/booking", "/v1/site/visit", "/v1/admin/reload"):
            # /claims/{claim_ref} still exists for GET and DELETE, so the reserved word "check" can yield 405.
            assert client.post(url, headers=headers(app), json={}).status_code in {404, 405}, url
        spec = app.openapi()
        assert "/v1/score" not in spec["paths"]
        assert "/v1/claims/check" not in spec["paths"]
        assert "/v1/recovery/triage" in spec["paths"]


def test_prior_auth_excludes_patient_uploads_and_recovery_and_keeps_model_readiness(product_app, monkeypatch):
    def no_recovery(*args, **kwargs):
        pytest.fail("Prior authorization tried to start the Recovery service")

    monkeypatch.setattr("rcm.api.app.RecoveryService", no_recovery)
    monkeypatch.setattr("rcm.api.app.TriageService", no_recovery)
    app = product_app("prior_auth")
    app.state.settings.platform_tenant = "hospital"  # an operator account: hospitals call this service by key
    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200
        assert client.get("/readyz").status_code == 503  # no PA models on disk
        assert not hasattr(app.state, "recovery")
        assert not hasattr(app.state, "triage")
        me = client.get("/v1/me", headers=headers(app)).json()
        assert me["products"] == ["prior_auth"]
        assert client.post("/v1/score", headers=headers(app), json={}).status_code != 404
        assert client.post("/v1/score", json={}).status_code == 401
        for url in ("/v1/recovery/triage", "/v1/claims", "/v1/claims/ABC", "/v1/batches", "/v1/outcomes/intelligence"):
            assert client.get(url, headers=headers(app)).status_code == 404, url
        for url in ("/v1/claims/check", "/v1/claims/upload", "/v1/dictation/process", "/v1/auth/demo", "/v1/dev/token"):
            assert client.post(url, headers=headers(app), json={}).status_code == 404, url
        assert set(app.openapi()["paths"]) >= {"/v1/score", "/v1/admin/api-keys"}
        assert "/v1/claims/check" not in app.openapi()["paths"]


def test_a_claims_subscription_does_not_unlock_recovery_storage(product_app):
    app = product_app("recovery")
    today = datetime.now(UTC).date()
    with app.state.sessions() as db:
        db.add(Tenant(id="hospital", name="Test hospital"))
        db.add(Subscription(tenant_id="hospital", service="claims", starts_on=today - timedelta(days=1),
                            ends_on=today + timedelta(days=30), grace_days=0))
        db.commit()
    with TestClient(app) as client:
        assert client.get("/v1/claims", headers=headers(app)).status_code == 403
        assert client.get("/v1/me", headers=headers(app)).json()["products"] == []


def test_readiness_fails_when_the_recovery_database_is_unavailable(product_app, monkeypatch):
    app = product_app("recovery")

    def offline():
        raise ConnectionError("unavailable")

    monkeypatch.setattr(app.state, "sessions", offline)
    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200
        assert client.get("/readyz").status_code == 503


def test_invalid_product_profile_cannot_silently_enable_the_suite():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, product_profile="recovrey")


@pytest.mark.parametrize("profile,endpoint", [("recovery", "/v1/claims"), ("claims", "/v1/claims/check")])
def test_restricted_production_requires_an_explicit_subscription(product_app, profile, endpoint):
    app = product_app(profile)
    app.state.settings.env = "prod"
    with app.state.sessions.begin() as db:  # a fresh entitlement snapshot, so the subscription check decides
        db.add(PlatformSetting(key=entitlements.SETTING, value={"version": 1,
                                                                 "verified_at": datetime.now(UTC).isoformat()}))
    if profile == "claims":
        app.state.settings.platform_tenant = "hospital"  # an operator account, so the subscription check decides
    with TestClient(app) as client:
        assert client.get("/v1/me", headers=headers(app)).json()["products"] == []
        admin = {"Authorization": "Bearer " + create_token(secret_value(app.state.settings.jwt_secret), "admin", "hospital", "admin", session_stamp=password_print(UserAccount(password_hash="unusable-test-password")))}
        assert client.get("/v1/admin/subscription", headers=admin).json()["services"] == []
        if profile == "recovery":
            result = client.get(endpoint, headers=headers(app))
        else:
            result = client.post(endpoint, headers=headers(app), json={})
        assert result.status_code == 403
        assert result.json()["error"]["code"] == "service_not_subscribed"


def test_operational_logs_do_not_copy_physician_tokens_or_unknown_urls(product_app, monkeypatch):
    app = product_app("recovery")
    info = Mock()
    monkeypatch.setattr("rcm.api.app.log.info", info)
    secret = "private-physician-link-token"
    with TestClient(app) as client:
        client.get(f"/v1/ask/{secret}")
        client.get(f"/unknown/{secret}")
    messages = [call.args[0] % call.args[1:] for call in info.call_args_list]
    assert any("/v1/ask/{token}" in m for m in messages)
    assert any("<unmatched>" in m for m in messages)
    assert all(secret not in m for m in messages)


def test_a_prior_auth_key_scores_for_its_licensed_hospital_and_stops_on_expiry(settings, service):
    config = settings.model_copy(update={"product_profile": "prior_auth", "env": "prod"})
    app = create_app(config, service)
    today = datetime.now(UTC).date()
    with app.state.sessions() as db:
        db.add(Tenant(id="hospital", name="Licensed test hospital"))
        account = UserAccount(tenant_id="hospital", username="admin", display_name="Test administrator", role="admin",
                              password_hash="unusable-test-password", created_by="test")
        db.add(account)
        db.add(UsagePlan(tenant_id="hospital", service="prior_auth", monthly_limit=1000, updated_by="test"))
        db.add(DataPolicy(tenant_id="hospital", version="v1", agreement_reference="SIGNED-TEST-AGREEMENT",
            purpose="Prior authorization checks", lawful_basis="contractual_necessity", retention_days=90, accepted_by="admin"))
        license_row = Subscription(tenant_id="hospital", service="prior_auth", starts_on=today - timedelta(days=2),
                                   ends_on=today + timedelta(days=30), grace_days=0)
        db.add(license_row)
        db.commit()
        license_id = license_row.id
    clear_cache()
    admin = {"Authorization": "Bearer " + create_token(secret_value(config.jwt_secret), "admin", "hospital", "admin",
                                                       session_stamp=password_print(account))}
    payload = {"tenant_id": "hospital", "lines": [{"line_id": "L1", "request_id": "R1",
               "request_datetime": "2025-05-03T10:00:00", "payer": "BUPA", "service_category": "Investigations",
               "service_code": "FMLAB-2023", "quantity": 1, "amount": 67.25}]}
    secret_key = "tq_pa_" + "s" * 32  # as Control issues it: only its SHA-256 reaches the deployment
    with app.state.sessions.begin() as db:
        db.add(ApiKey(tenant_id="hospital", name="Hospital HIS", prefix=secret_key[:12], role="operator",
                      services=["prior_auth"], key_hash=hashlib.sha256(secret_key.encode()).hexdigest(),
                      created_by="control", expires_at=datetime.now(UTC) + timedelta(days=30)))
        db.add(PlatformSetting(key=entitlements.SETTING, value={"version": 1,
                                                                 "verified_at": datetime.now(UTC).isoformat()}))
    with TestClient(app) as client:
        assert client.post("/v1/admin/api-keys", headers=admin, json={"name": "Hospital HIS"}).status_code == 403
        key = {"X-API-Key": secret_key}
        assert client.get("/readyz").status_code == 200
        scored = client.post("/v1/score", headers=key, json=payload)
        assert scored.status_code == 200
        assert scored.json()["lines"][0]["line_id"] == "L1"
        assert client.post("/v1/score", headers=key, json={**payload, "tenant_id": "other"}).status_code == 403
        assert client.get("/v1/admin/users", headers=key).status_code == 403
        with app.state.sessions() as db:
            row = db.get(Subscription, license_id)
            row.ends_on = today - timedelta(days=1)
            db.commit()
        clear_cache()
        expired = client.post("/v1/score", headers=key, json=payload)
        assert expired.status_code == 402
        assert expired.json()["error"]["code"] == "subscription_expired"
    clear_cache()
