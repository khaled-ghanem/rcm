"""Backups and restore drills in Control (rcm.control.data), from a stubbed boto3: only names, sizes, times and counts
are kept, an unreadable result keeps nothing, and a deployment without a successful drill in 30 days raises an alert."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from rcm.config.settings import secret_value
from rcm.control.app import create_control_app
from rcm.control.models import OperatorAudit, RestoreDrill, ServerAction
from rcm.platform.identity import create_token

INSTANCE = "i-016f35b58bffb5e84"
FILES = [{"name": "rcm-20261110T000000Z.db", "bytes": 81920, "time": 1789000000},
         {"name": "rcm-20261101T000000Z.db", "bytes": 77824, "time": 1788200000}]
DRILL = {"kind": "restore_drill", "backup": "rcm-20261110T000000Z.db", "ok": True, "seconds": 7, "integrity": "ok",
         "missing": [], "tables": {"claims": [4, 5], "tenants": [2, 2]}}


class Aws:
    def __init__(self):
        self.sent, self.output, self.status = [], "", "Success"

    def send_command(self, **kwargs):
        self.sent.append(kwargs)
        return {"Command": {"CommandId": f"cmd-{len(self.sent)}"}}

    def get_command_invocation(self, **kwargs):
        return {"Status": self.status, "StandardOutputContent": self.output, "StandardErrorContent": ""}


@pytest.fixture()
def aws():
    return Aws()


@pytest.fixture()
def control(platform_settings, tmp_path, aws):
    settings = platform_settings.model_copy(update={"product_profile": "control",
        "control_database_url": f"sqlite:///{tmp_path / 'control.db'}", "platform_tenant": "control-owner",
        "bootstrap_admin_username": "operator-admin", "bootstrap_admin_password": "Synthetic-Test-Password-123",
        "control_server_instance_id": INSTANCE})
    with TestClient(create_control_app(settings)) as client:
        client.app.state.aws_client = lambda service: aws
        login = client.post("/v1/auth/login", json={"username": "operator-admin",
            "password": "Synthetic-Test-Password-123", "console": "admin"})
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        yield client


def act(control, aws, action, output, status="Success"):
    made = control.post("/v1/control/server/actions", json={"deployment": "demo", "action": action})
    assert made.status_code == 202, made.text
    aws.output, aws.status = output, status
    return control.get(f"/v1/control/server/actions/{made.json()['id']}").json()


def demo(control):
    return next(d for d in control.get("/v1/control/server/data").json()["deployments"] if d["name"] == "demo")


def audit(control):
    with control.app.state.sessions() as db:
        return [(a.action, a.detail) for a in db.scalars(select(OperatorAudit).order_by(OperatorAudit.id))]


def test_the_backups_listing_keeps_names_sizes_and_times(control, aws):
    assert demo(control)["backups"] is None
    act(control, aws, "backups", "backup copies: 2\nRESULT " + json.dumps({"kind": "backups", "keep": 14, "files": FILES}))
    assert demo(control)["backups"] == FILES
    # a backup lists the copies again
    act(control, aws, "backup", "backup: ok\nRESULT " + json.dumps({"kind": "backups", "keep": 14, "files": FILES[:1]}))
    assert demo(control)["backups"] == FILES[:1] and demo(control)["listed_at"]


def test_a_restore_drill_is_recorded_with_counts_only(control, aws):
    act(control, aws, "restore-drill", "drill: ok\nRESULT " + json.dumps(DRILL))
    data = demo(control)
    assert data["last_drill"] == data["last_ok_drill"]
    drill = data["last_drill"]
    assert drill["ok"] is True and drill["backup"] == DRILL["backup"] and drill["seconds"] == 7
    assert (drill["tables"], drill["rows"], drill["live_rows"]) == (2, 6, 7)
    with control.app.state.sessions() as db:
        assert db.scalar(select(RestoreDrill)).tables == {"claims": [4, 5], "tenants": [2, 2]}
    assert ("restore_drill_recorded", {"deployment": "demo", "backup": DRILL["backup"], "ok": True, "seconds": 7}) in audit(control)
    # a failed drill is kept as failed; the last successful one stays shown
    act(control, aws, "restore-drill", "drill: FAILED\nRESULT " + json.dumps({**DRILL, "ok": False, "integrity": "malformed"}),
        status="Failed")
    data = demo(control)
    assert data["last_drill"]["ok"] is False and data["last_ok_drill"]["ok"] is True


@pytest.mark.parametrize("line", [
    "drill: ok",  # no result line
    "RESULT not json",
    "RESULT " + json.dumps({**DRILL, "kind": "backups"}),
    "RESULT " + json.dumps({**DRILL, "tables": {"claims": ["Ahmad Ali, MRN 123", 5]}}),
    "RESULT " + json.dumps({**DRILL, "tables": {"claims; drop table x": [4, 5]}}),
    "RESULT " + json.dumps({**DRILL, "backup": "patient name.db"}),
    "RESULT " + json.dumps({**DRILL, "ok": "yes"}),
    "RESULT " + json.dumps({**DRILL, "seconds": -1}),
])
def test_an_unreadable_result_keeps_nothing_and_is_audited_by_its_kind_only(control, aws, line):
    act(control, aws, "restore-drill", line)
    with control.app.state.sessions() as db:
        assert db.scalars(select(RestoreDrill)).all() == []
    unreadable = [d for a, d in audit(control) if a == "server_result_unreadable"]
    if line == "drill: ok":
        assert unreadable[0]["problem"] == "missing"
    assert len(unreadable) == 1 and "Ahmad" not in json.dumps(unreadable) and "patient" not in json.dumps(unreadable)


def test_a_deployment_without_a_good_drill_in_30_days_raises_an_alert(control, aws):
    codes = lambda: {(a["code"]) for a in control.get("/v1/control/overview").json()["alerts"]}  # noqa: E731
    act(control, aws, "status", "api: Up")
    assert "restore_drill_overdue" not in codes()  # Control started acting on it today: not due yet
    with control.app.state.sessions.begin() as db:
        db.execute(update(ServerAction).values(requested_at=datetime.now(UTC) - timedelta(days=31)))
    assert "restore_drill_overdue" in codes()
    act(control, aws, "restore-drill", "RESULT " + json.dumps({**DRILL, "ok": False}), status="Failed")
    assert "restore_drill_overdue" in codes()  # a failed drill does not count
    act(control, aws, "restore-drill", "RESULT " + json.dumps(DRILL))
    assert "restore_drill_overdue" not in codes()
    with control.app.state.sessions.begin() as db:
        db.execute(update(RestoreDrill).values(at=datetime.now(UTC) - timedelta(days=40)))
    alert = next(a for a in control.get("/v1/control/overview").json()["alerts"] if a["code"] == "restore_drill_overdue")
    assert alert["severity"] == "warning"


def test_only_the_owner_reads_the_deployments_data(control):
    secret = secret_value(control.app.state.settings.jwt_secret)
    for token in (create_token(secret, "operator-admin", "other", "admin", console="admin"),
                  create_token(secret, "someone", "control-owner", "viewer", console="app")):
        answer = control.get("/v1/control/server/data", headers={"Authorization": "Bearer " + token})
        assert answer.status_code in {401, 403}
    assert control.get("/v1/control/server/data", headers={"Authorization": ""}).status_code == 401
