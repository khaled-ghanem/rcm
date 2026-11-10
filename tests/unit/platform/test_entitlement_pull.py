"""A product deployment pulls its signed entitlements from Control and applies only a valid, newer snapshot."""

import base64
import json
import logging
import os
import stat
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select, update

from rcm.control import keys as control_keys
from rcm.control.app import create_control_app
from rcm.control.models import Alert, Deployment, EntitlementPull
from rcm.control.pull import canonical
from rcm.db.models import ApiKey, PlatformSetting, Subscription, Tenant
from rcm.db.session import create_schema, make_engine, make_session_factory
from rcm.platform.metering.models import UsagePlan
from rcm.platform.operations import entitlements

PRIVATE, PUBLIC = control_keys.generate()


@pytest.fixture()
def control(platform_settings, tmp_path):
    settings = platform_settings.model_copy(update={"product_profile": "control",
        "control_database_url": f"sqlite:///{tmp_path / 'control.db'}", "platform_tenant": "control-owner",
        "bootstrap_admin_username": "operator-admin", "bootstrap_admin_password": "Synthetic-Test-Password-123",
        "control_signing_key": SecretStr(PRIVATE)})
    with TestClient(create_control_app(settings)) as client:
        login = client.post("/v1/auth/login", json={"username": "operator-admin",
            "password": "Synthetic-Test-Password-123", "console": "admin"})
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        yield client


@pytest.fixture()
def product(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'deployment.db'}")
    create_schema(engine)
    return make_session_factory(engine)


def deployment(control, profile="prior_auth"):
    made = control.post("/v1/control/deployments", json={"name": f"{profile} service", "environment": "production",
                                                         "product": profile})
    assert made.status_code == 201
    return made.json()


def settings_for(platform_settings, node, profile="prior_auth", **updates):
    return platform_settings.model_copy(update={"product_profile": profile, "control_public_key": PUBLIC,
        "control_agent_url": "http://control-api/v1/control/ingest", "control_agent_key": node["agent_key"], **updates})


def customer(control, service="prior_auth", tenant="hospital-a"):
    org = control.post("/v1/control/organizations", json={"tenant_id": tenant, "name": "Synthetic hospital"}).json()
    today = date.today()
    sub = control.post("/v1/control/subscriptions", json={"organization_id": org["id"], "service": service,
        "starts_on": (today - timedelta(days=1)).isoformat(), "ends_on": (today + timedelta(days=30)).isoformat(),
        "monthly_limit": 500, "per_minute": 120}).json()
    return org, sub


def issue(control, org, service="prior_auth"):
    made = control.post("/v1/control/api-keys", json={"organization_id": org["id"], "service": service, "name": "HIS"})
    assert made.status_code == 201
    return made.json()


class Replay:
    """A client that answers the pull with a fixed body (to test what a deployment does with a bad snapshot)."""

    def __init__(self, body):
        self.body = body

    def get(self, url, headers=None):
        return httpx.Response(200, json=self.body)


def signed(payload: dict) -> dict:
    text = canonical(payload)
    return {"payload": text.decode(), "signature": control_keys.sign(text, PRIVATE)}


def test_a_deployment_applies_its_signed_snapshot_once(control, product, platform_settings):
    node = deployment(control)
    org, _ = customer(control)
    key = issue(control, org)
    settings = settings_for(platform_settings, node)
    assert entitlements.sync_once(settings, product, control) == "applied"
    with product() as db:
        assert db.get(Tenant, "hospital-a").name == "Synthetic hospital"
        sub = db.scalar(select(Subscription).where(Subscription.tenant_id == "hospital-a"))
        assert sub.service == "prior_auth" and sub.suspended_at is None and sub.updated_by == "control"
        plan = db.get(UsagePlan, ("hospital-a", "prior_auth"))
        assert plan.monthly_limit == 500 and plan.per_minute == 120 and plan.enabled
        row = db.scalar(select(ApiKey))
        assert row.prefix == key["prefix"] and row.services == ["prior_auth"] and len(row.key_hash) == 64
        assert key["key"] not in str(db.get(PlatformSetting, entitlements.SETTING).value)
    assert entitlements.sync_once(settings, product, control) == "unchanged"
    with control.app.state.sessions() as db:
        assert db.get(EntitlementPull, node["id"]).pulled_at is not None


def test_a_key_revoked_in_control_is_revoked_after_one_sync_and_a_local_revocation_sticks(
        control, product, platform_settings):
    node = deployment(control)
    org, _ = customer(control)
    first, second = issue(control, org), issue(control, org)
    settings = settings_for(platform_settings, node)
    entitlements.sync_once(settings, product, control)
    control.post(f"/v1/control/api-keys/{first['id']}/revoke", json={"reason": "Rotated by the hospital"})
    with product.begin() as db:  # the operator's emergency revocation on the deployment
        db.execute(update(ApiKey).where(ApiKey.prefix == second["prefix"]).values(revoked_at=datetime.now(UTC)))
    assert entitlements.sync_once(settings, product, control) == "applied"
    with product() as db:
        rows = {r.prefix: r for r in db.scalars(select(ApiKey))}
    assert rows[first["prefix"]].revoked_at is not None and rows[second["prefix"]].revoked_at is not None


def test_a_tampered_an_old_or_another_services_snapshot_changes_nothing(control, product, platform_settings, caplog):
    node = deployment(control)
    customer(control)
    settings = settings_for(platform_settings, node)
    body = control.get("/v1/control/entitlements", headers={"X-Control-Agent-Key": node["agent_key"]}).json()
    payload = json.loads(body["payload"])
    assert entitlements.sync_once(settings, product, Replay(body)) == "applied"
    stored = lambda: product().get(PlatformSetting, entitlements.SETTING).value  # noqa: E731
    before = stored()
    richer = json.dumps({**payload, "subscriptions": [{**payload["subscriptions"][0], "monthly_limit": None}]},
                        sort_keys=True, separators=(",", ":"))
    with caplog.at_level(logging.WARNING):
        assert entitlements.sync_once(settings, product, Replay({**body, "payload": richer})) == "bad_signature"
        assert entitlements.sync_once(settings, product,
                                      Replay(signed({**payload, "version": payload["version"] - 1}))) == "old_version"
        assert entitlements.sync_once(settings, product, Replay(signed({**payload, "service": "claims"}))) == "wrong_service"
        late = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()
        assert entitlements.sync_once(settings, product, Replay(signed({**payload, "issued_at": late}))) == "clock"
        other = settings.model_copy(update={"control_public_key": control_keys.generate()[1]})
        assert entitlements.sync_once(other, product, Replay(body)) == "bad_signature"
    assert stored() == before
    with product() as db:
        assert db.get(UsagePlan, ("hospital-a", "prior_auth")).monthly_limit == 500
    assert "hospital-a" not in caplog.text and body["signature"] not in caplog.text


def test_a_deployment_of_another_service_gets_only_its_own_slice(control, product, platform_settings):
    customer(control, "prior_auth", "hospital-a")
    customer(control, "claims", "hospital-b")
    node = deployment(control, "claims")
    payload = json.loads(control.get("/v1/control/entitlements",
                                     headers={"X-Control-Agent-Key": node["agent_key"]}).json()["payload"])
    assert payload["service"] == "claims" and [o["tenant_id"] for o in payload["organizations"]] == ["hospital-b"]
    wrong = settings_for(platform_settings, node, "prior_auth")
    assert entitlements.sync_once(wrong, product, control) == "wrong_service"


def test_the_pull_refuses_a_wrong_agent_key_a_disabled_deployment_and_the_suite(control):
    node = deployment(control)
    assert control.get("/v1/control/entitlements").status_code == 401
    assert control.get("/v1/control/entitlements", headers={"X-Control-Agent-Key": "tq_agent_wrong"}).status_code == 401
    suite = deployment(control, "suite")
    assert control.get("/v1/control/entitlements", headers={"X-Control-Agent-Key": suite["agent_key"]}).status_code == 409
    control.post(f"/v1/control/deployments/{node['id']}/disable", json={"reason": "Server retired today"})
    assert control.get("/v1/control/entitlements", headers={"X-Control-Agent-Key": node["agent_key"]}).status_code == 401


def test_a_deployment_that_stops_pulling_raises_an_alert(control, platform_settings, product):
    node = deployment(control)
    with control.app.state.sessions.begin() as db:
        db.execute(update(Deployment).where(Deployment.id == node["id"]).values(
            created_at=datetime.now(UTC) - timedelta(minutes=6)))
    codes = {a["code"] for a in control.get("/v1/control/overview").json()["alerts"]}
    assert "entitlements_not_pulled" in codes
    assert entitlements.sync_once(settings_for(platform_settings, node), product, control) == "applied"
    overview = control.get("/v1/control/overview").json()
    assert "entitlements_not_pulled" not in {a["code"] for a in overview["alerts"]}
    assert overview["deployments"][0]["entitlements_pulled_at"] is not None  # shown on the Control page
    with control.app.state.sessions() as db:
        assert db.scalar(select(Alert).where(Alert.code == "entitlements_not_pulled")).state == "resolved"


def test_the_private_key_never_reaches_logs_answers_or_settings_output(control, platform_settings, product, caplog,
                                                                       tmp_path, capsys):
    node = deployment(control)
    with caplog.at_level(logging.DEBUG):
        answer = control.get("/v1/control/entitlements", headers={"X-Control-Agent-Key": node["agent_key"]})
        entitlements.sync_once(settings_for(platform_settings, node), product, control)
    for text in (caplog.text, answer.text, repr(control.app.state.settings), str(control.app.state.settings)):
        assert PRIVATE not in text
    env = tmp_path / "private" / "control.env"
    env.parent.mkdir()
    env.write_text("RCM_ENV=prod\n")
    control_keys.main(["--env", str(env)])
    printed = capsys.readouterr().out
    written = env.read_text()
    private = next(line.split("=", 1)[1] for line in written.splitlines() if line.startswith("RCM_CONTROL_SIGNING_KEY="))
    assert printed.strip() == "RCM_CONTROL_PUBLIC_KEY=" + control_keys.public_of(private)
    assert private not in printed and written.startswith("RCM_ENV=prod\n")
    assert stat.S_IMODE(os.stat(env).st_mode) == 0o600
    with pytest.raises(SystemExit):
        control_keys.main(["--env", str(env)])
    assert env.read_text() == written and private not in capsys.readouterr().out
    assert len(base64.b64decode(private)) == 32


def test_freshness_fails_closed_only_in_prod_on_a_service_profile(product, platform_settings):
    at = datetime.now(UTC)
    prod = platform_settings.model_copy(update={"env": "prod", "product_profile": "prior_auth",
                                                "jwt_secret": "j" * 40, "hash_secret": "h" * 40})
    assert entitlements.stale(prod, product, at)  # never synced
    with product.begin() as db:
        db.add(PlatformSetting(key=entitlements.SETTING, value={"version": 1,
                               "verified_at": (at - timedelta(hours=71)).isoformat()}))
    assert not entitlements.stale(prod, product, at)
    assert entitlements.stale(prod, product, at + timedelta(hours=2))  # 73 hours
    for other in ({"env": "test"}, {"product_profile": "suite"}):
        assert not entitlements.stale(prod.model_copy(update=other), product, at + timedelta(hours=2))


def test_a_restored_control_with_a_new_epoch_is_accepted_once_and_audited(control, product, platform_settings):
    from rcm.control.entitlements import new_epoch
    from rcm.db.models import AuditLog

    node = deployment(control)
    org, _ = customer(control)
    key = issue(control, org)
    settings = settings_for(platform_settings, node)
    body = control.get("/v1/control/entitlements", headers={"X-Control-Agent-Key": node["agent_key"]}).json()
    payload = json.loads(body["payload"])
    assert entitlements.sync_once(settings, product, Replay(body)) == "applied"
    with product.begin() as db:  # the operator's emergency revocation before the restore
        db.execute(update(ApiKey).where(ApiKey.prefix == key["prefix"]).values(revoked_at=datetime.now(UTC)))
    with control.app.state.sessions.begin() as db:  # the restore steps renew the epoch
        renewed = new_epoch(db, "test", "Restored from the nightly backup")
    assert renewed != payload["epoch"]
    restored = signed({**payload, "epoch": renewed, "version": payload["version"] - 1})
    assert entitlements.sync_once(settings, product, Replay(restored)) == "epoch_changed"
    assert entitlements.sync_once(settings, product, Replay(restored)) == "unchanged"
    older = signed({**payload, "epoch": renewed, "version": payload["version"] - 2})
    assert entitlements.sync_once(settings, product, Replay(older)) == "old_version"
    with product() as db:
        entries = db.scalars(select(AuditLog).where(AuditLog.action == "epoch_changed")).all()
        assert len(entries) == 1 and entries[0].detail["previous_epoch"] == payload["epoch"]
        assert db.scalar(select(ApiKey).where(ApiKey.prefix == key["prefix"])).revoked_at is not None
    pulled = json.loads(control.get("/v1/control/entitlements",
                                    headers={"X-Control-Agent-Key": node["agent_key"]}).json()["payload"])
    assert pulled["epoch"] == renewed


def test_a_same_epoch_lower_version_stays_rejected(control, product, platform_settings):
    node = deployment(control)
    customer(control)
    settings = settings_for(platform_settings, node)
    body = control.get("/v1/control/entitlements", headers={"X-Control-Agent-Key": node["agent_key"]}).json()
    payload = json.loads(body["payload"])
    entitlements.sync_once(settings, product, Replay(body))
    lower = signed({**payload, "version": payload["version"] - 1})
    assert entitlements.sync_once(settings, product, Replay(lower)) == "old_version"
    missing = {k: v for k, v in payload.items() if k != "epoch"}
    assert entitlements.sync_once(settings, product, Replay(signed(missing))) == "malformed"
