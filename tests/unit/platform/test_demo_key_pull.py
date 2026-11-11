"""The demo pulls its keys from Control, signed, and enforces them locally: issue, revoke, tamper, restore, and 409s."""

import json
import logging
import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select, update

from rcm.api.app import create_app
from rcm.config.settings import secret_value
from rcm.control import keys as control_keys
from rcm.control.app import create_control_app
from rcm.control.models import Alert, Deployment, OperatorAudit
from rcm.control.pull import canonical
from rcm.db.models import AuditLog, DemoInvite, PlatformSetting
from rcm.platform.identity import create_token, decode_token
from rcm.platform.operations import demo_keys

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


def register(control, name="Demo", environment="demo", product="suite"):
    made = control.post("/v1/control/deployments", json={"name": name, "environment": environment, "product": product})
    assert made.status_code == 201
    return made.json()


def demo_settings(platform_settings, node, **updates):
    return platform_settings.model_copy(update={"product_profile": "suite", "demo_tenant": "sandbox",
        "platform_tenant": "teriaq", "control_public_key": PUBLIC,
        "control_agent_url": "http://control-api/v1/control/ingest", "control_agent_key": node["agent_key"], **updates})


@pytest.fixture()
def demo(control, platform_settings):
    node = register(control)
    settings = demo_settings(platform_settings, node)
    app = create_app(settings)
    client = TestClient(app, raise_server_exceptions=False)
    admin = {"Authorization": "Bearer " + create_token(secret_value(settings.jwt_secret), "sara.admin", "teriaq", "admin",
                                                       console="admin")}
    return SimpleNamespace(node=node, settings=settings, app=app, client=client, admin=admin,
                           sessions=app.state.sessions, sync=lambda client=control: demo_keys.sync_once(
                               settings, app.state.sessions, client))


def issue(control, **body):
    made = control.post("/v1/control/demo-invites", json={"name": "Dr Sara", "organization": "Doha Clinic",
                                                          "email": "sara@clinic.example", **body})
    assert made.status_code == 201, made.text
    return made.json()


def sign_in(demo, key):
    return demo.client.post("/v1/auth/demo", json={"key": key})


class Replay:
    """A client that answers the pull with a fixed body (to test what the demo does with a bad snapshot)."""

    def __init__(self, body):
        self.body = body

    def get(self, url, headers=None):
        return httpx.Response(200, json=self.body)


def signed(payload: dict) -> dict:
    text = canonical(payload)
    return {"payload": text.decode(), "signature": control_keys.sign(text, PRIVATE)}


def pulled(control, node) -> tuple[dict, dict]:
    body = control.get("/v1/control/demo-keys", headers={"X-Control-Agent-Key": node["agent_key"]}).json()
    return body, json.loads(body["payload"])


def test_a_key_issued_in_control_opens_the_demo_after_one_pull(control, demo):
    made = issue(control)
    assert sign_in(demo, made["key"]).status_code == 401  # not yet: Control never calls the demo
    assert demo.sync() == "applied"
    opened = sign_in(demo, made["key"])
    assert opened.status_code == 200
    session = decode_token(secret_value(demo.settings.jwt_secret), opened.json()["access_token"])
    assert (session.tenant_id, session.role, session.user_id) == ("sandbox", "operator", f"demo:{made['prefix']}")
    assert demo.sync() == "unchanged"
    with demo.sessions() as db:
        row = db.scalar(select(DemoInvite))
        assert row.prefix == made["prefix"] and len(row.key_hash) == 64 and row.created_by == "control"
        assert row.name == "Dr Sara" and row.organization == "Doha Clinic" and row.email == "sara@clinic.example"
        assert row.tenant_id == "teriaq" and row.uses == 1
    listed = demo.client.get("/v1/admin/demo-invites", headers=demo.admin).json()
    assert listed["managed_by_control"] is True and [i["prefix"] for i in listed["invites"]] == [made["prefix"]]
    assert "key" not in listed["invites"][0]


def test_a_key_revoked_in_control_stops_after_one_pull(control, demo):
    made, other = issue(control), issue(control, name="Mr Ali")
    demo.sync()
    assert sign_in(demo, made["key"]).status_code == 200
    control.post(f"/v1/control/demo-invites/{made['id']}/revoke", json={"reason": "The prospect asked us to stop"})
    assert sign_in(demo, made["key"]).status_code == 200  # until the demo pulls: the pull model, no push
    assert demo.sync() == "applied"
    refused = sign_in(demo, made["key"])
    assert refused.status_code == 401 and refused.json()["error"]["code"] == "invalid_demo_key"
    assert sign_in(demo, other["key"]).status_code == 200
    with demo.sessions() as db:
        assert {r.prefix: r.revoked_at is not None for r in db.scalars(select(DemoInvite))} == {
            made["prefix"]: True, other["prefix"]: False}
        actions = [a.action for a in db.scalars(select(AuditLog).where(AuditLog.object_type == "demo_invite"))]
        assert actions.count("demo_key_revoked") == 1 and actions.count("demo_key_created") == 2


def test_a_key_control_no_longer_lists_is_revoked_here_too(control, demo):
    made = issue(control)
    demo.sync()
    _, payload = pulled(control, demo.node)
    assert demo.sync(Replay(signed({**payload, "version": payload["version"] + 1, "keys": []}))) == "applied"
    assert sign_in(demo, made["key"]).status_code == 401
    with demo.sessions() as db:
        assert db.scalar(select(DemoInvite)).revoked_at is not None


def test_a_tampered_an_old_or_another_services_snapshot_changes_nothing(control, demo, caplog):
    made = issue(control)
    body, payload = pulled(control, demo.node)
    assert demo.sync(Replay(body)) == "applied"
    stored = lambda: demo.sessions().get(PlatformSetting, demo_keys.SETTING).value  # noqa: E731
    before = stored()
    revoked = json.dumps({**payload, "keys": [{**payload["keys"][0], "revoked_at": "2026-01-01T00:00:00+00:00"}]},
                         sort_keys=True, separators=(",", ":"))
    richer = json.dumps({**payload, "keys": [{**payload["keys"][0], "expires_at": "2099-01-01T00:00:00+00:00"}]},
                        sort_keys=True, separators=(",", ":"))
    bad = {**payload["keys"][0], "sha256": "z" * 64}
    late = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()
    other = demo.settings.model_copy(update={"control_public_key": control_keys.generate()[1]})
    with caplog.at_level(logging.WARNING):
        assert demo.sync(Replay({**body, "payload": revoked})) == "bad_signature"  # an unsigned change of the list
        assert demo.sync(Replay({**body, "payload": richer})) == "bad_signature"
        assert demo.sync(Replay(signed({**payload, "version": payload["version"] - 1}))) == "old_version"
        assert demo.sync(Replay(signed({**payload, "service": "recovery"}))) == "wrong_service"  # an entitlement snapshot
        assert demo.sync(Replay(signed({**payload, "issued_at": late}))) == "clock"
        assert demo.sync(Replay(signed({**payload, "kind": "entitlements"}))) == "malformed"
        assert demo_keys.sync_once(other, demo.sessions, Replay(body)) == "bad_signature"
        # a signed list with one broken entry is refused whole: the good keys in it are not applied either
        newer = {**payload, "version": payload["version"] + 1}
        assert demo.sync(Replay(signed({**newer, "keys": [bad, payload["keys"][0]]}))) == "malformed"
        assert demo.sync(Replay(signed({**newer, "keys": [{k: v for k, v in payload["keys"][0].items() if k != "name"}]}))) \
            == "malformed"
        assert demo.sync(Replay({"payload": "not json", "signature": body["signature"]})) == "bad_signature"
        assert demo.sync(Replay({})) == "malformed"
    assert stored() == before
    with demo.sessions() as db:
        row = db.scalar(select(DemoInvite))
        assert row.revoked_at is None and row.expires_at.year < 2090
    assert sign_in(demo, made["key"]).status_code == 200
    assert "Dr Sara" not in caplog.text and body["signature"] not in caplog.text


def test_the_demos_own_issue_and_revoke_answer_409_while_it_pulls_and_get_stays(control, demo, platform_settings):
    made = issue(control)
    demo.sync()
    with demo.sessions() as db:
        local_id = db.scalar(select(DemoInvite.id))
    posted = demo.client.post("/v1/admin/demo-invites", json={"name": "Visitor"}, headers=demo.admin)
    assert posted.status_code == 409 and posted.json()["error"]["code"] == "managed_by_control"
    deleted = demo.client.delete(f"/v1/admin/demo-invites/{local_id}", headers=demo.admin)
    assert deleted.status_code == 409 and deleted.json()["error"]["code"] == "managed_by_control"
    assert demo.client.get("/v1/admin/demo-invites", headers=demo.admin).status_code == 200
    assert sign_in(demo, made["key"]).status_code == 200  # the 409 changed nothing
    # a non-admin is refused before anything else
    viewer = {"Authorization": "Bearer " + create_token(secret_value(demo.settings.jwt_secret), "v", "teriaq", "viewer")}
    assert demo.client.post("/v1/admin/demo-invites", json={"name": "x"}, headers=viewer).status_code == 403
    # without Control's settings (a laptop, the tests) the routes work as they always did
    for missing in ({"control_agent_url": ""}, {"control_public_key": ""}, {"control_agent_key": SecretStr("")},
                    {"demo_tenant": ""}):
        local = TestClient(create_app(demo.settings.model_copy(update={
            "database_url": f"sqlite:///{platform_settings.data_dir / 'local.db'}", **missing})),
            raise_server_exceptions=False)
        got = local.post("/v1/admin/demo-invites", json={"name": "Visitor"}, headers=demo.admin)
        assert got.status_code == (409 if "demo_tenant" in missing else 201), (missing, got.text)
        if "demo_tenant" in missing:
            assert got.json()["error"]["code"] == "no_demo"
        else:
            assert local.get("/v1/admin/demo-invites", headers=demo.admin).json()["managed_by_control"] is False


def test_keys_made_on_the_demo_before_keep_working_and_a_local_revocation_sticks(control, demo, platform_settings):
    # a key made on the demo itself, before it pulled (the local route works while the settings are absent)
    before = demo.settings.model_copy(update={"control_agent_url": ""})
    local_app = create_app(before)
    local = TestClient(local_app, raise_server_exceptions=False)
    old = local.post("/v1/admin/demo-invites", json={"name": "Earlier visitor"}, headers=demo.admin).json()
    assert local.post("/v1/auth/demo", json={"key": old["key"]}).status_code == 200
    made = issue(control)
    assert demo.sync() == "applied"  # Control does not list the old key, and does not revoke it
    assert sign_in(demo, old["key"]).status_code == 200 and sign_in(demo, made["key"]).status_code == 200
    with demo.sessions() as db:
        rows = {r.name: r for r in db.scalars(select(DemoInvite))}
        assert rows["Earlier visitor"].created_by == "sara.admin" and rows["Earlier visitor"].revoked_at is None
        assert rows["Earlier visitor"].key_hash != rows["Dr Sara"].key_hash
    # the operator's emergency revocation on the demo stays whatever Control says
    with demo.sessions.begin() as db:
        db.execute(update(DemoInvite).where(DemoInvite.prefix == made["prefix"]).values(revoked_at=datetime.now(UTC)))
    other = issue(control, name="Mr Ali")
    assert demo.sync() == "applied"
    assert sign_in(demo, made["key"]).status_code == 401 and sign_in(demo, other["key"]).status_code == 200
    # Control cannot take a key over: the same hash under another owner is left as it is
    _, payload = pulled(control, demo.node)
    with demo.sessions.begin() as db:
        db.execute(update(DemoInvite).where(DemoInvite.prefix == other["prefix"]).values(created_by="sara.admin"))
    assert demo.sync(Replay(signed({**payload, "version": payload["version"] + 1, "keys": []}))) == "applied"
    assert sign_in(demo, other["key"]).status_code == 200


def test_a_restored_control_may_lower_the_version_but_a_revoked_key_stays_revoked(control, demo):
    made = issue(control)
    demo.sync()
    control.post(f"/v1/control/demo-invites/{made['id']}/revoke", json={"reason": "The prospect asked us to stop"})
    assert demo.sync() == "applied"
    body, payload = pulled(control, demo.node)
    old_state = {**payload, "version": 1, "keys": [{**payload["keys"][0], "revoked_at": None}]}
    assert demo.sync(Replay(signed(old_state))) == "old_version"  # the same epoch: an old snapshot is refused
    restored = {**old_state, "epoch": "e" * 32}  # Control's database came back from a backup: a new epoch
    assert demo.sync(Replay(signed(restored))) == "epoch_changed"
    assert sign_in(demo, made["key"]).status_code == 401
    with demo.sessions() as db:
        assert db.scalar(select(DemoInvite)).revoked_at is not None
        entry = db.scalar(select(AuditLog).where(AuditLog.action == "epoch_changed", AuditLog.object_type == "demo_keys"))
        assert entry.detail["previous_version"] == payload["version"] and entry.detail["version"] == 1
        assert db.get(PlatformSetting, demo_keys.SETTING).value["version"] == 1


def test_only_the_deployment_registered_as_the_demo_pulls_demo_keys(control, platform_settings):
    path = "/v1/control/demo-keys"
    assert control.get(path).status_code == 401
    assert control.get(path, headers={"X-Control-Agent-Key": "tq_agent_wrong"}).status_code == 401
    assert control.get(path, headers={"X-Control-Agent-Key": "x" * 201}).status_code == 401
    service = register(control, "Recovery", "production", "recovery")
    production = register(control, "Subscribers' suite", "production", "suite")
    staging_demo = register(control, "Demo of another kind", "demo", "claims")
    for node in (service, production, staging_demo):
        answer = control.get(path, headers={"X-Control-Agent-Key": node["agent_key"]})
        assert answer.status_code == 409 and answer.json()["error"]["code"] == "no_demo_deployment"
    demo_node = register(control)
    assert control.get(path, headers={"X-Control-Agent-Key": demo_node["agent_key"]}).status_code == 200
    control.post(f"/v1/control/deployments/{demo_node['id']}/disable", json={"reason": "Server retired today"})
    assert control.get(path, headers={"X-Control-Agent-Key": demo_node["agent_key"]}).status_code == 401
    # and the demo's agent key does not open the entitlement pull of a service
    other = register(control)
    assert control.get("/v1/control/entitlements", headers={"X-Control-Agent-Key": other["agent_key"]}).status_code == 409


def test_a_key_never_reaches_logs_the_audit_or_the_demos_tables_but_as_a_hash(control, demo, caplog):
    with caplog.at_level(logging.DEBUG):
        made = issue(control)
        demo.sync()
        assert sign_in(demo, made["key"]).status_code == 200
        control.post(f"/v1/control/demo-invites/{made['id']}/revoke", json={"reason": "The prospect asked us to stop"})
        demo.sync()
        assert sign_in(demo, made["key"]).status_code == 401
    key = made["key"]
    assert key not in caplog.text and demo.node["agent_key"] not in caplog.text
    assert key not in control.get("/v1/control/audit").text
    with control.app.state.sessions() as db:
        assert key not in str([(a.object_id, a.detail) for a in db.scalars(select(OperatorAudit))])
    with demo.sessions() as db:
        every = [vars(r) for model in (DemoInvite, AuditLog, PlatformSetting) for r in db.scalars(select(model))]
        assert key not in str(every)
        assert "sara@clinic.example" not in str([vars(r) for r in db.scalars(select(AuditLog))])
        assert key not in str(db.get(PlatformSetting, demo_keys.SETTING).value)


def test_the_pull_loop_runs_in_the_api_process_only_when_the_demo_is_set_up_for_it(control, demo, platform_settings,
                                                                                  monkeypatch):
    made = issue(control)
    stop = threading.Event()

    class Once:
        def get(self, url, headers=None):
            stop.set()  # one round, then the loop ends
            return control.get(url, headers=headers)

    demo_keys.run(demo.settings, demo.sessions, stop, Once())
    assert sign_in(demo, made["key"]).status_code == 200
    started = []

    def record(settings, sessions, stop, client=None):
        started.append(settings.product_profile)

    monkeypatch.setattr(demo_keys, "run", record)
    with TestClient(demo.app):
        pass
    deadline = datetime.now(UTC) + timedelta(seconds=5)
    while not started and datetime.now(UTC) < deadline:
        threading.Event().wait(0.05)
    assert started == ["suite"]
    started.clear()
    for off in ({"control_agent_url": ""}, {"demo_tenant": ""}, {"control_public_key": ""}):
        with TestClient(create_app(demo.settings.model_copy(update={
                "database_url": f"sqlite:///{platform_settings.data_dir / 'off.db'}", **off}))):
            pass
    threading.Event().wait(0.3)
    assert started == []


def test_a_demo_that_stops_pulling_raises_the_alert_but_one_that_never_started_does_not(control, demo):
    codes = lambda: {a["code"] for a in control.get("/v1/control/overview").json()["alerts"]}  # noqa: E731
    with control.app.state.sessions.begin() as db:
        db.execute(update(Deployment).where(Deployment.id == demo.node["id"]).values(
            created_at=datetime.now(UTC) - timedelta(hours=2)))
    assert "entitlements_not_pulled" not in codes()  # still on its own local keys
    assert demo.sync() == "applied"
    assert "entitlements_not_pulled" not in codes()
    with control.app.state.sessions.begin() as db:
        from rcm.control.models import EntitlementPull

        db.execute(update(EntitlementPull).where(EntitlementPull.deployment_id == demo.node["id"]).values(
            pulled_at=datetime.now(UTC) - timedelta(minutes=10)))
    assert "entitlements_not_pulled" in codes()
    assert demo.sync() == "unchanged"
    assert "entitlements_not_pulled" not in codes()
    with control.app.state.sessions() as db:
        assert db.scalar(select(Alert).where(Alert.code == "entitlements_not_pulled")).state == "resolved"
