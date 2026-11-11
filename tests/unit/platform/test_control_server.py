"""The owner runs the main server from Control through AWS (a stubbed boto3 here): exactly one document, three checked
values, one action per deployment at a time, every request and result in Control's audit, never a secret."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from rcm.config.settings import secret_value
from rcm.control.app import create_control_app
from rcm.control.models import OperatorAudit, ServerAction
from rcm.platform.identity import create_token

INSTANCE = "i-016f35b58bffb5e84"


class Refused(Exception):
    """What botocore's ClientError looks like to Control: a code in `response`, a message that must not be kept."""

    def __init__(self, code: str):
        super().__init__(f"{code}: arn:aws:iam::123456789012:role/secret-detail")
        self.response = {"Error": {"Code": code, "Message": "secret-detail"}}


class Aws:
    """EC2 and SSM as boto3 clients answer them; every call recorded."""

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.status, self.output, self.fail, self.missing = "InProgress", "", None, False
        self.commands = 0

    def _record(self, name, kwargs):
        self.calls.append((name, kwargs))
        if self.fail:
            raise Refused(self.fail)

    def describe_instances(self, **kwargs):
        self._record("describe_instances", kwargs)
        return {"Reservations": [{"Instances": [{"InstanceId": INSTANCE, "State": {"Name": "running"},
                "InstanceType": "m7i-flex.large", "LaunchTime": datetime(2026, 11, 11, 8, 0, tzinfo=UTC)}]}]}

    def start_instances(self, **kwargs):
        self._record("start_instances", kwargs)
        return {"StartingInstances": [{"InstanceId": INSTANCE, "CurrentState": {"Name": "pending"}}]}

    def stop_instances(self, **kwargs):
        self._record("stop_instances", kwargs)
        return {"StoppingInstances": [{"InstanceId": INSTANCE, "CurrentState": {"Name": "stopping"}}]}

    def send_command(self, **kwargs):
        self._record("send_command", kwargs)
        self.commands += 1
        return {"Command": {"CommandId": f"cmd-{self.commands}"}}

    def get_command_invocation(self, **kwargs):
        self.calls.append(("get_command_invocation", kwargs))
        if self.missing:
            raise Refused("InvocationDoesNotExist")
        return {"Status": self.status, "StandardOutputContent": self.output, "StandardErrorContent": ""}

    def sent(self):
        return [kwargs for name, kwargs in self.calls if name == "send_command"]


@pytest.fixture()
def aws():
    return Aws()


@pytest.fixture()
def control(platform_settings, tmp_path, aws):
    settings = platform_settings.model_copy(update={"product_profile": "control",
        "control_database_url": f"sqlite:///{tmp_path / 'control.db'}", "platform_tenant": "control-owner",
        "bootstrap_admin_username": "operator-admin", "bootstrap_admin_password": "Synthetic-Test-Password-123",
        "control_server_instance_id": INSTANCE, "control_server_deployments": "demo,recovery"})
    with TestClient(create_control_app(settings)) as client:
        client.app.state.aws_client = lambda service: aws
        login = client.post("/v1/auth/login", json={"username": "operator-admin",
            "password": "Synthetic-Test-Password-123", "console": "admin"})
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        yield client


def send(control, action="restart", deployment="demo", tag=""):
    return control.post("/v1/control/server/actions", json={"action": action, "deployment": deployment, "tag": tag})


def finish(control, aws, action_id, status="Success", output="api: Up 3 seconds"):
    aws.status, aws.output = status, output
    return control.get(f"/v1/control/server/actions/{action_id}").json()


def audit_rows(control):
    with control.app.state.sessions() as db:
        return [(a.actor, a.action, a.object_id, a.detail) for a in db.scalars(select(OperatorAudit).order_by(OperatorAudit.id))]


@pytest.mark.parametrize("action,tag", [("status", ""), ("restart", ""), ("backup", ""), ("demo-reset", ""),
                                        ("deploy", "v2026.11.2")])
def test_each_action_sends_exactly_the_one_document_with_its_three_values(control, aws, action, tag):
    made = send(control, action, "demo", tag)
    assert made.status_code == 202, made.text
    assert made.json()["status"] == "pending" and made.json()["command_id"] == "cmd-1" and made.json()["running"]
    assert aws.sent() == [{"InstanceIds": [INSTANCE], "DocumentName": "teriaq-server-action",
                           "Parameters": {"action": [action], "deployment": ["demo"], "tag": [tag]},
                           "Comment": f"Teriaq Control: {action} demo"}]
    progress = control.get(f"/v1/control/server/actions/{made.json()['id']}").json()
    assert progress["status"] == "in_progress"
    assert aws.calls[-1] == ("get_command_invocation", {"CommandId": "cmd-1", "InstanceId": INSTANCE})
    done = finish(control, aws, made.json()["id"])
    assert done["status"] == "success" and done["output"] == "api: Up 3 seconds" and not done["running"]
    assert done["finished_at"] is not None


BAD = [
    {"action": "restart", "deployment": "Demo"}, {"action": "restart", "deployment": "../etc"},
    {"action": "restart", "deployment": "demo;id"}, {"action": "restart", "deployment": "d"},
    {"action": "restart", "deployment": "x" * 32}, {"action": "deploy", "deployment": "demo"},
    {"action": "deploy", "deployment": "demo", "tag": "v1.2"}, {"action": "deploy", "deployment": "demo", "tag": "main"},
    {"action": "deploy", "deployment": "demo", "tag": "v1.2.3;id"}, {"action": "deploy", "deployment": "demo", "tag": "v1.2.3\nid"},
    {"action": "restart", "deployment": "demo", "tag": "v1.2.3"}, {"action": "demo-reset", "deployment": "recovery"},
    {"action": "rm -rf /", "deployment": "demo"}, {"action": "shell", "deployment": "demo"},
    {"action": "restart", "deployment": "demo", "command": "id"}, {"action": "restart", "deployment": "demo", "script": "x"},
    {"deployment": "demo"}, {"action": "restart"}, {"action": ["restart"], "deployment": "demo"},
]


@pytest.mark.parametrize("body", BAD)
def test_a_bad_name_a_bad_tag_or_a_free_command_is_refused_before_aws_is_called(control, aws, body):
    answer = control.post("/v1/control/server/actions", json=body)
    assert answer.status_code == 422, (body, answer.status_code)
    assert aws.calls == []
    with control.app.state.sessions() as db:
        assert db.scalars(select(ServerAction)).all() == []


def test_a_known_deployment_that_is_not_on_the_server_is_refused_before_aws(control, aws):
    # a service name is a known deployment, but not one to act on until Control has deployed it
    answer = send(control, "restart", "claims")
    assert answer.status_code == 422 and answer.json()["error"]["code"] == "unknown_deployment"
    assert send(control, "restart", "billing").status_code == 422  # and no other name at all
    assert aws.calls == []


ROUTES = [("get", "/v1/control/server/status"), ("post", "/v1/control/server/start"), ("post", "/v1/control/server/stop"),
          ("post", "/v1/control/server/actions"), ("get", "/v1/control/server/actions"),
          ("get", "/v1/control/server/actions/00000000-0000-0000-0000-000000000000")]


@pytest.mark.parametrize("method,path", ROUTES)
def test_only_the_owner_reaches_the_server_routes(control, aws, method, path):
    secret = secret_value(control.app.state.settings.jwt_secret)
    other = create_token(secret, "operator-admin", "other", "admin", console="admin")
    viewer = create_token(secret, "someone", "control-owner", "viewer", console="app")
    for headers in ({"Authorization": ""}, {"Authorization": "Bearer " + other}, {"Authorization": "Bearer " + viewer}):
        kwargs = {"json": {"action": "restart", "deployment": "demo"}} if method == "post" else {}
        answer = getattr(control, method)(path, headers=headers, **kwargs)
        assert answer.status_code in {401, 403}, (headers, answer.status_code)
    assert aws.calls == []


def test_a_running_action_blocks_a_second_one_on_that_deployment_and_a_stop(control, aws):
    first = send(control, "deploy", "demo", "v1.0.0").json()
    second = send(control, "restart", "demo")
    assert second.status_code == 409 and second.json()["error"]["code"] == "action_running"
    stop = control.post("/v1/control/server/stop")
    assert stop.status_code == 409 and stop.json()["error"]["code"] == "action_running"
    assert send(control, "backup", "recovery").status_code == 202  # another deployment is not blocked
    assert len(aws.sent()) == 2 and not any(name == "stop_instances" for name, _ in aws.calls)
    finish(control, aws, first["id"], "Failed", "build and start: failed")
    assert send(control, "restart", "demo").status_code == 202  # free again once the first is over


def test_the_audit_records_every_action_and_never_a_secret_or_an_env_value(control, aws, platform_settings):
    made = send(control, "deploy", "demo", "v1.2.3").json()
    noisy = "RCM_JWT_SECRET=hunter2-env-value\napi_key: tq_pa_SECRETvalue\nAWS_SECRET_ACCESS_KEY=abc123\n" + "x" * 5000
    finish(control, aws, made["id"], "Success", noisy)
    rows = audit_rows(control)
    requested = [r for r in rows if r[1] == "server_action_requested"]
    finished = [r for r in rows if r[1] == "server_action_finished"]
    assert len(requested) == 1 and len(finished) == 1
    actor, _, object_id, detail = requested[0]
    assert (actor, object_id) == ("operator-admin", made["id"])
    assert detail == {"action": "deploy", "deployment": "demo", "tag": "v1.2.3", "command_id": "cmd-1"}
    detail = finished[0][3]
    assert detail["status"] == "success" and detail["command_id"] == "cmd-1" and detail["tag"] == "v1.2.3"
    assert len(detail["output"]) == 2000 and "RCM_JWT_SECRET=[masked]" in detail["output"]
    text = str(rows) + control.get("/v1/control/audit").text + control.get("/v1/control/server/actions").text
    for secret in ("hunter2-env-value", "tq_pa_SECRETvalue", "abc123", secret_value(platform_settings.jwt_secret),
                   secret_value(platform_settings.hash_secret)):
        assert secret not in text
    # a second look at a finished action audits nothing more
    control.get(f"/v1/control/server/actions/{made['id']}")
    assert len([r for r in audit_rows(control) if r[1] == "server_action_finished"]) == 1


def test_an_aws_refusal_is_audited_by_its_code_only_and_frees_the_deployment(control, aws):
    aws.fail = "AccessDeniedException"
    answer = send(control, "restart", "demo")
    assert answer.status_code == 502 and answer.json()["error"]["code"] == "aws_error"
    assert "secret-detail" not in answer.text
    failed = [r for r in audit_rows(control) if r[1] == "server_action_failed"]
    assert failed[0][3] == {"action": "restart", "deployment": "demo", "tag": "", "error": "AccessDeniedException"}
    assert "secret-detail" not in str(audit_rows(control))
    aws.fail = None
    assert send(control, "restart", "demo").status_code == 202


def test_status_shows_the_server_and_each_deployments_last_report(control, aws):
    made = control.post("/v1/control/deployments", json={"name": "Demo", "environment": "demo", "product": "suite"})
    assert made.status_code == 201
    running = send(control, "backup", "demo").json()
    status = control.get("/v1/control/server/status").json()
    assert status["configured"] is True and status["error"] is None
    assert status["instance"] == {"id": INSTANCE, "state": "running", "type": "m7i-flex.large",
                                  "launched_at": "2026-11-11T08:00:00+00:00"}
    demo, recovery = status["deployments"]
    assert demo["name"] == "demo" and demo["demo"] is True and demo["report"]["name"] == "Demo"
    assert demo["report"]["stale"] is True and demo["running"]["id"] == running["id"]
    assert recovery["report"] is None and recovery["running"] is None and recovery["demo"] is False
    aws.fail = "UnauthorizedOperation"
    assert control.get("/v1/control/server/status").json()["error"] == "UnauthorizedOperation"


def test_start_and_stop_go_to_aws_and_the_audit(control, aws):
    assert control.post("/v1/control/server/start").json() == {"instance": INSTANCE, "state": "pending"}
    assert control.post("/v1/control/server/stop").json() == {"instance": INSTANCE, "state": "stopping"}
    assert [c for c in aws.calls if c[0] != "describe_instances"] == [
        ("start_instances", {"InstanceIds": [INSTANCE]}), ("stop_instances", {"InstanceIds": [INSTANCE]})]
    actions = [(r[1], r[2], r[3]) for r in audit_rows(control) if r[1].startswith("server_")]
    assert actions == [("server_start_requested", INSTANCE, {"state": "pending"}),
                       ("server_stop_requested", INSTANCE, {"state": "stopping"})]
    aws.fail = "IncorrectInstanceState"
    assert control.post("/v1/control/server/stop").status_code == 502
    assert audit_rows(control)[-1][1:] == ("server_stop_failed", INSTANCE, {"error": "IncorrectInstanceState"})


def test_without_an_instance_the_page_says_so_and_nothing_reaches_aws(control, aws):
    control.app.state.settings = control.app.state.settings.model_copy(update={"control_server_instance_id": ""})
    status = control.get("/v1/control/server/status").json()
    assert status["configured"] is False and status["instance"] is None
    for answer in (send(control), control.post("/v1/control/server/start"), control.post("/v1/control/server/stop")):
        assert answer.status_code == 503 and answer.json()["error"]["code"] == "server_not_configured"
    assert aws.calls == []


def test_an_invocation_not_yet_known_stays_pending_and_a_lost_one_is_closed_after_an_hour(control, aws):
    made = send(control, "restart", "demo").json()
    aws.missing = True
    assert control.get(f"/v1/control/server/actions/{made['id']}").json()["status"] == "pending"
    with control.app.state.sessions.begin() as db:
        db.execute(update(ServerAction).values(requested_at=datetime.now(UTC) - timedelta(hours=2)))
    listed = control.get("/v1/control/server/actions").json()["actions"]
    assert listed[0]["status"] == "unknown" and listed[0]["running"] is False
    assert [r for r in audit_rows(control) if r[1] == "server_action_finished"][0][3]["status"] == "unknown"
    assert send(control, "restart", "demo").status_code == 202


def test_the_list_holds_the_last_twenty(control, aws):
    for _ in range(22):
        made = send(control, "status", "demo").json()
        finish(control, aws, made["id"])
    listed = control.get("/v1/control/server/actions").json()["actions"]
    assert len(listed) == 20 and all(a["status"] == "success" for a in listed)
    assert control.get("/v1/control/server/actions/00000000-0000-0000-0000-000000000000").status_code == 404
