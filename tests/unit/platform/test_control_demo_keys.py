"""The owner issues and revokes demo keys in Control: owner only, audited, the key shown once, only its SHA-256 kept."""

import hashlib
import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from rcm.config.settings import secret_value
from rcm.control.app import create_control_app
from rcm.control.demo_keys import demo_version
from rcm.control.models import ControlDemoInvite, OperatorAudit
from rcm.platform.identity import create_token

ROUTES = [("get", "/v1/control/demo-invites"), ("post", "/v1/control/demo-invites"),
          ("post", "/v1/control/demo-invites/00000000-0000-0000-0000-000000000000/revoke")]


@pytest.fixture()
def control(platform_settings, tmp_path):
    settings = platform_settings.model_copy(update={"product_profile": "control",
        "control_database_url": f"sqlite:///{tmp_path / 'control.db'}", "platform_tenant": "control-owner",
        "bootstrap_admin_username": "operator-admin", "bootstrap_admin_password": "Synthetic-Test-Password-123"})
    with TestClient(create_control_app(settings)) as client:
        login = client.post("/v1/auth/login", json={"username": "operator-admin",
            "password": "Synthetic-Test-Password-123", "console": "admin"})
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        yield client


def issue(control, **body):
    made = control.post("/v1/control/demo-invites", json={"name": "Dr Sara", "organization": "Doha Clinic",
                                                          "email": "sara@clinic.example", **body})
    assert made.status_code == 201, made.text
    return made.json()


def test_the_owner_issues_a_key_once_and_control_keeps_only_its_sha256(control, caplog):
    caplog.set_level(logging.DEBUG)
    made = issue(control)
    key = made["key"]
    assert key.startswith("tq_demo_") and len(key) == len("tq_demo_") + 32 and made["prefix"] == key[:12]
    assert made["state"] == "active" and made["name"] == "Dr Sara" and made["created_by"] == "operator-admin"
    listed = control.get("/v1/control/demo-invites").text
    assert key not in listed and hashlib.sha256(key.encode()).hexdigest() not in listed
    with control.app.state.sessions() as db:
        row = db.scalar(select(ControlDemoInvite))
        assert row.sha256 == hashlib.sha256(key.encode()).hexdigest()  # the rule of Control's API keys
        audit = [a for a in db.scalars(select(OperatorAudit).order_by(OperatorAudit.id))]
        assert audit[-1].action == "demo_key_issued" and audit[-1].object_id == row.id
        assert key not in str([a.detail for a in audit]) and row.sha256 not in str([a.detail for a in audit])
        assert "sara@clinic.example" not in str([a.detail for a in audit])  # the prospect's contact is not audited
    assert key not in control.get("/v1/control/audit").text
    assert key not in caplog.text


def test_a_key_lasts_seven_days_unless_asked_and_never_more_than_sixty(control):
    from datetime import UTC, datetime, timedelta

    def left(made):
        return (datetime.fromisoformat(made["expires_at"]) - datetime.now(UTC)) / timedelta(days=1)

    assert 6.9 < left(issue(control)) <= 7
    assert 2.9 < left(issue(control, days=3)) <= 3
    assert control.post("/v1/control/demo-invites", json={"name": "x", "days": 61}).status_code == 422
    assert control.post("/v1/control/demo-invites", json={"name": ""}).status_code == 422
    assert control.post("/v1/control/demo-invites", json={"name": "x", "extra": 1}).status_code == 422


def test_revoking_needs_a_reason_is_audited_and_changes_the_version(control):
    made = issue(control)
    path = f"/v1/control/demo-invites/{made['id']}/revoke"
    assert control.post(path, json={"reason": "short"}).status_code == 422
    assert control.post(path, json={}).status_code == 422
    with control.app.state.sessions() as db:
        before = demo_version(db)
    revoked = control.post(path, json={"reason": "The prospect asked us to stop"})
    assert revoked.status_code == 200 and revoked.json()["state"] == "revoked"
    assert revoked.json()["revoked_reason"] == "The prospect asked us to stop"
    with control.app.state.sessions() as db:
        assert demo_version(db) > before
        entry = db.scalar(select(OperatorAudit).where(OperatorAudit.action == "demo_key_revoked"))
        assert entry.detail["reason"] == "The prospect asked us to stop" and entry.detail["prefix"] == made["prefix"]
        assert made["key"] not in str(entry.detail)
    assert control.post(path, json={"reason": "A second revoke changes nothing"}).status_code == 200
    with control.app.state.sessions() as db:
        assert len(db.scalars(select(OperatorAudit).where(OperatorAudit.action == "demo_key_revoked")).all()) == 1
    missing = "/v1/control/demo-invites/00000000-0000-0000-0000-000000000000/revoke"
    assert control.post(missing, json={"reason": "No such demo key here"}).status_code == 404


def test_the_demo_version_moves_only_with_demo_key_changes(control):
    with control.app.state.sessions() as db:
        assert demo_version(db) == 0
    control.post("/v1/control/organizations", json={"tenant_id": "hospital-a", "name": "Synthetic hospital"})
    with control.app.state.sessions() as db:
        assert demo_version(db) == 0
    issue(control)
    with control.app.state.sessions() as db:
        assert demo_version(db) > 0


@pytest.mark.parametrize("method,path", ROUTES)
def test_only_the_owner_reaches_the_demo_key_routes(control, method, path):
    other = create_token(secret_value(control.app.state.settings.jwt_secret), "operator-admin", "other", "admin", console="admin")
    viewer = create_token(secret_value(control.app.state.settings.jwt_secret), "someone", "control-owner", "viewer", console="app")
    for headers in ({"Authorization": ""}, {"Authorization": "Bearer " + other}, {"Authorization": "Bearer " + viewer}):
        kwargs = {"json": {"name": "x", "reason": "A long enough reason"}} if method == "post" else {}
        answer = getattr(control, method)(path, headers=headers, **kwargs)
        assert answer.status_code in {401, 403}, (headers, answer.status_code)
    with control.app.state.sessions() as db:
        assert db.scalars(select(ControlDemoInvite)).all() == []
