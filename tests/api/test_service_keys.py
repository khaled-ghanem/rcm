"""Service keys from Control: one prefix per service, compared by SHA-256, revoked within one sync, and a deployment
that cannot confirm its entitlements fails closed in prod."""

import hashlib
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from rcm.api.app import create_app
from rcm.config import Settings
from rcm.config.settings import secret_value
from rcm.control import keys as control_keys
from rcm.control.app import create_control_app
from rcm.db.models import ApiKey, AuditLog, PlatformSetting
from rcm.platform.identity import create_token, key_hash
from rcm.platform.operations import entitlements
from rcm.subscriptions.access import clear_cache

PRIVATE, PUBLIC = control_keys.generate()
CLAIM = {"claim_ref": "C1", "payer": "BUPA", "items": []}


@pytest.fixture()
def deployment(settings):
    def make(profile, **updates):
        clear_cache()
        return create_app(settings.model_copy(update={"product_profile": profile, "platform_tenant": "teriaq",
                                                      "registry_dir": settings.data_dir / "none", **updates}))

    yield make
    clear_cache()


def add_key(app, key, services, *, created_by="control", hashed=None):
    with app.state.sessions.begin() as db:
        db.add(ApiKey(tenant_id="hospital", name="HIS", prefix=key[:12], role="operator", services=services,
                      key_hash=hashed or hashlib.sha256(key.encode()).hexdigest(), created_by=created_by,
                      expires_at=datetime.now(UTC) + timedelta(days=30)))


def person(app, tenant, role="admin", console="admin"):
    return {"Authorization": "Bearer " + create_token(secret_value(app.state.settings.jwt_secret), f"{role}-{tenant}", tenant, role,
                                                       console=console)}


def test_another_services_key_is_refused_before_any_lookup(deployment):
    prior_auth, documentation = deployment("prior_auth"), deployment("documentation")
    with TestClient(prior_auth) as client:
        refused = client.post("/v1/score", headers={"X-API-Key": "tq_cl_" + "a" * 32}, json={})
        assert refused.status_code == 403 and refused.json()["error"]["code"] == "api_key_service"
    with TestClient(documentation) as client:
        refused = client.post("/v1/dictation/process", headers={"X-API-Key": "tq_pa_" + "b" * 32}, data={"text": "x"})
        assert refused.status_code == 403 and refused.json()["error"]["code"] == "api_key_service"


def test_a_service_key_is_compared_by_its_sha256_and_a_legacy_key_by_the_hmac(deployment):
    app = deployment("claims")
    good, hmac_stored, legacy = "tq_cl_" + "g" * 32, "tq_cl_" + "h" * 32, "tq_live_" + "l" * 32
    add_key(app, good, ["claims"])
    add_key(app, hmac_stored, ["claims"], hashed=key_hash(hmac_stored, secret_value(app.state.settings.hash_secret)))
    add_key(app, legacy, ["claims"], created_by="admin", hashed=key_hash(legacy, secret_value(app.state.settings.hash_secret)))
    with TestClient(app) as client:
        assert client.get("/v1/me", headers={"X-API-Key": good}).status_code == 200
        assert client.get("/v1/me", headers={"X-API-Key": hmac_stored}).status_code == 401
        assert client.get("/v1/me", headers={"X-API-Key": legacy}).status_code == 200
        assert client.get("/v1/me", headers={"X-API-Key": "unprefixed-" + "k" * 32}).status_code == 401
        operator = person(app, "teriaq")
        made = client.post("/v1/admin/api-keys", headers=operator, json={"name": "HIS"})
        assert made.status_code == 403 and made.json()["error"]["code"] == "keys_from_control"
        hospital = person(app, "hospital")
        for method, url in (("get", "/v1/me"), ("get", "/v1/admin/api-keys"), ("get", "/v1/admin/api-usage")):
            refused = getattr(client, method)(url, headers=hospital)
            assert refused.status_code == 403 and refused.json()["error"]["code"] == "operator_only", url


def test_a_key_revoked_in_control_fails_after_one_sync(deployment, platform_settings_for_control):
    control_settings, product_updates = platform_settings_for_control
    with TestClient(create_control_app(control_settings)) as control:
        login = control.post("/v1/auth/login", json={"username": "operator-admin",
                                                     "password": "Synthetic-Test-Password-123", "console": "admin"})
        control.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        node = control.post("/v1/control/deployments", json={"name": "claims", "environment": "production",
                                                             "product": "claims"}).json()
        org = control.post("/v1/control/organizations", json={"tenant_id": "hospital", "name": "Synthetic"}).json()
        today = date.today()
        control.post("/v1/control/subscriptions", json={"organization_id": org["id"], "service": "claims",
            "starts_on": (today - timedelta(days=1)).isoformat(), "ends_on": (today + timedelta(days=30)).isoformat()})
        issued = control.post("/v1/control/api-keys", json={"organization_id": org["id"], "service": "claims",
                                                            "name": "HIS"}).json()
        app = deployment("claims", control_agent_key=node["agent_key"], **product_updates)
        settings = app.state.settings
        assert entitlements.sync_once(settings, app.state.sessions, control) == "applied"
        with TestClient(app) as client:
            key = {"X-API-Key": issued["key"]}
            assert client.get("/v1/me", headers=key).status_code == 200
            control.post(f"/v1/control/api-keys/{issued['id']}/revoke", json={"reason": "The HIS was replaced"})
            assert client.get("/v1/me", headers=key).status_code == 200  # until the deployment syncs
            assert entitlements.sync_once(settings, app.state.sessions, control) == "applied"
            assert client.get("/v1/me", headers=key).status_code == 401


def test_the_operator_revokes_a_key_locally_with_a_reason(deployment):
    app = deployment("prior_auth")
    key = "tq_pa_" + "r" * 32
    add_key(app, key, ["prior_auth"])
    url = f"/v1/owner/tenants/hospital/api-keys/{key[:12]}/revoke"
    with TestClient(app) as client:
        assert client.post(url, headers=person(app, "hospital"), json={"reason": "Leaked in a ticket"}).status_code == 403
        assert client.post(url, headers=person(app, "teriaq"), json={"reason": "short"}).status_code == 422
        done = client.post(url, headers=person(app, "teriaq"), json={"reason": "Leaked in a support ticket"})
        assert done.status_code == 200
        assert client.get("/v1/me", headers={"X-API-Key": key}).status_code == 401
    with app.state.sessions() as db:
        entry = db.scalar(select(AuditLog).where(AuditLog.action == "api_key_revoked_locally"))
        assert entry.user_id == "teriaq:admin-teriaq" and entry.detail["reason"] == "Leaked in a support ticket"
        assert key not in str(entry.detail)


@pytest.mark.parametrize("hours,stale", [(73, True), (71, False)])
def test_prod_fails_closed_after_the_grace_and_keeps_health_and_sign_in(deployment, hours, stale):
    app = deployment("recovery", env="prod")
    with app.state.sessions.begin() as db:
        db.add(PlatformSetting(key=entitlements.SETTING, value={
            "version": 1, "verified_at": (datetime.now(UTC) - timedelta(hours=hours)).isoformat()}))
    with TestClient(app) as client:
        answer = client.get("/v1/recovery/triage")
        if stale:
            assert answer.status_code == 503 and answer.json()["error"]["code"] == "entitlements_stale"
        else:
            assert answer.status_code == 401  # served: the request reaches sign-in checks
        assert client.get("/healthz").status_code == 200
        assert client.get("/readyz").json() == {"status": "ready"}
        assert client.get("/v1/auth/options").status_code == 200
        assert client.post("/v1/auth/login", json={"username": "nobody", "password": "x" * 12}).status_code == 401


@pytest.mark.parametrize("profile,env", [("suite", "prod"), ("recovery", "test")])
def test_the_suite_and_non_prod_never_fail_closed(deployment, profile, env):
    app = deployment(profile, env=env)
    with TestClient(app) as client:
        assert client.get("/v1/recovery/triage").status_code == 401


@pytest.fixture()
def platform_settings_for_control(settings, tmp_path):
    control = settings.model_copy(update={"product_profile": "control", "platform_tenant": "control-owner",
        "control_database_url": f"sqlite:///{tmp_path / 'control.db'}", "bootstrap_admin_username": "operator-admin",
        "bootstrap_admin_password": "Synthetic-Test-Password-123", "control_signing_key": SecretStr(PRIVATE)})
    product = {"control_public_key": PUBLIC, "control_agent_url": "http://control-api/v1/control/ingest"}
    return control, product


def test_every_key_call_counts_in_the_keys_minute(deployment):
    app = deployment("documentation", api_key_per_minute=2)
    key = "tq_doc_" + "m" * 32
    add_key(app, key, ["documentation"])
    with TestClient(app) as client:
        assert [client.get("/v1/me", headers={"X-API-Key": key}).status_code for _ in range(2)] == [200, 200]
        limited = client.get("/v1/dictation/encounters/E1", headers={"X-API-Key": key})
        assert limited.status_code == 429 and limited.json()["error"]["code"] == "api_key_rate_limit"


def test_documentation_calls_reserve_and_settle_usage(deployment, tmp_path):
    from tests.api.test_dictation_routes import TEXT, FakeClient, FakeTranscriber

    from rcm.platform.metering.models import UsageBucket

    app = deployment("documentation")
    app.state.dictation.client, app.state.dictation.transcriber = FakeClient(), FakeTranscriber()
    operator = person(app, "teriaq")
    period = datetime.now(UTC).strftime("%Y-%m")
    with TestClient(app) as client:
        assert client.post("/v1/dictation/process", headers=operator, data={"text": TEXT}).status_code == 201
        assert client.post("/v1/dictation/process", headers=operator, data={}).status_code == 422  # released
    with app.state.sessions() as db:
        bucket = db.get(UsageBucket, ("teriaq", "documentation", period))
        assert (bucket.used, bucket.reserved, bucket.completed_requests) == (1, 0, 1)


OWNER_WRITES = [
    ("post", "/v1/owner/tenants", {"id": "hospital-b", "name": "Synthetic B",
                                   "admin": {"username": "b.admin", "password": "a long admin password"}}),
    ("put", "/v1/owner/tenants/hospital/services/prior_auth", {"starts_on": "2026-01-01", "ends_on": "2026-12-31"}),
    ("delete", "/v1/owner/tenants/hospital/services/prior_auth", None),
    ("put", "/v1/owner/tenants/hospital/api-plans/prior_auth", {"monthly_limit": 100}),
]


@pytest.mark.parametrize("method,url,body", OWNER_WRITES)
def test_the_owner_console_defers_to_control_when_the_deployment_pulls(deployment, method, url, body):
    app = deployment("prior_auth", control_agent_url="https://control.example.test/v1/control/ingest")
    with TestClient(app) as client:
        kwargs = {"json": body} if body is not None else {}
        answer = getattr(client, method)(url, headers=person(app, "teriaq"), **kwargs)
        assert answer.status_code == 409 and answer.json()["error"]["code"] == "managed_by_control"


def test_the_suite_owner_console_is_unchanged_and_the_emergency_revoke_stays(deployment):
    suite = deployment("suite", control_agent_url="https://control.example.test/v1/control/ingest")
    with TestClient(suite) as client:
        owner = person(suite, "teriaq")
        assert client.post("/v1/owner/tenants", headers=owner, json=OWNER_WRITES[0][2]).status_code == 201
        assert client.put("/v1/owner/tenants/hospital-b/api-plans/prior_auth", headers=owner,
                          json={"monthly_limit": 100}).status_code == 200
    pulling = deployment("prior_auth", control_agent_url="https://control.example.test/v1/control/ingest")
    key = "tq_pa_" + "e" * 32
    add_key(pulling, key, ["prior_auth"])
    with TestClient(pulling) as client:
        revoked = client.post(f"/v1/owner/tenants/hospital/api-keys/{key[:12]}/revoke", headers=person(pulling, "teriaq"),
                              json={"reason": "Leaked in a support ticket"})
        assert revoked.status_code == 200


def test_settings_never_print_a_secret(settings):
    secrets = {"control_agent_key": "tq_agent_SYNTHETIC_AGENT", "jwt_secret": "J" * 40, "hash_secret": "H" * 40,
               "data_key": "SYNTHETIC_DATA_KEY", "database_url": "postgresql://teriaq:SYNTHETIC_PASSWORD@db/rcm",
               "anthropic_api_key": "SYNTHETIC_ANTHROPIC", "paymob_hmac_secret": "SYNTHETIC_HMAC"}
    loaded = Settings(_env_file=None, **secrets)
    for text in (repr(loaded), str(loaded), str(loaded.model_dump())):
        for value in secrets.values():
            assert value not in text
    assert secret_value(loaded.control_agent_key) == "tq_agent_SYNTHETIC_AGENT"
