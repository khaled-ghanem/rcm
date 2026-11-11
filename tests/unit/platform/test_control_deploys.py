"""Deploying and retiring a service from Control (rcm.control.deploys), with a stubbed boto3 and a fake Cloudflare API:
a subscription is required, the enrollment code is single use and short-lived and never logged or audited, secrets
never travel in SSM parameters, and tunnel routes and DNS records come and go without touching the others."""

import hashlib
import json
import logging
import re
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select, update

from rcm.config.settings import secret_value
from rcm.control import keys as control_keys
from rcm.control.app import create_control_app
from rcm.control.models import Deployment, Enrollment, OperatorAudit, ServerAction
from rcm.platform.identity import create_token
from rcm.platform.metering.service import digest

INSTANCE = "i-016f35b58bffb5e84"
TOKEN = "cf-token-SYNTHETIC-never-shown"
ACCOUNT, ZONE, TUNNEL = "a" * 32, "b" * 32, "c" * 8 + "-" + "c" * 4 + "-" + "c" * 4 + "-" + "c" * 4 + "-" + "c" * 12
PRIVATE, PUBLIC = control_keys.generate()


class Aws:
    """SSM and EC2 as boto3 answers them; each sent command recorded; one status for every invocation."""

    def __init__(self):
        self.sent: list[dict] = []
        self.status = "InProgress"

    def send_command(self, **kwargs):
        self.sent.append(kwargs)
        return {"Command": {"CommandId": f"cmd-{len(self.sent)}"}}

    def get_command_invocation(self, **kwargs):
        return {"Status": self.status, "StandardOutputContent": "done", "StandardErrorContent": ""}

    def describe_instances(self, **kwargs):
        return {"Reservations": [{"Instances": [{"InstanceId": INSTANCE, "State": {"Name": "running"},
                                                 "InstanceType": "m7i-flex.large"}]}]}


class FakeCloudflare:
    """The tunnel's configuration and the zone's DNS records, as Cloudflare's API keeps them."""

    def __init__(self):
        self.config = {"ingress": [{"hostname": "demo.teriaqhealth.com", "service": "http://localhost:8180"},
                                   {"hostname": "app.teriaqhealth.com", "service": "http://localhost:8080"},
                                   {"service": "http_status:404"}], "warp-routing": {"enabled": False}}
        self.dns = [{"id": "d-demo", "type": "CNAME", "name": "demo.teriaqhealth.com", "content": f"{TUNNEL}.cfargotunnel.com"},
                    {"id": "d-mail", "type": "CNAME", "name": "mail.teriaqhealth.com", "content": "elsewhere.example"}]
        self.requests: list[tuple[str, str]] = []
        self.fail: tuple[int, int] | None = None

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == f"Bearer {TOKEN}"
        self.requests.append((request.method, request.url.path))
        if self.fail:
            return httpx.Response(self.fail[0], json={"success": False, "errors": [{"code": self.fail[1], "message": TOKEN}]})
        path = request.url.path.removeprefix("/client/v4")
        if path == f"/accounts/{ACCOUNT}/cfd_tunnel/{TUNNEL}/configurations":
            if request.method == "PUT":
                self.config = json.loads(request.content)["config"]
            return httpx.Response(200, json={"success": True, "result": {"config": self.config}})
        if path == f"/zones/{ZONE}/dns_records" and request.method == "GET":
            name = request.url.params["name"]
            return httpx.Response(200, json={"success": True, "result": [r for r in self.dns if r["name"] == name]})
        if path == f"/zones/{ZONE}/dns_records" and request.method == "POST":
            record = {**json.loads(request.content), "id": f"d-{len(self.dns)}"}
            self.dns.append(record)
            return httpx.Response(200, json={"success": True, "result": record})
        if path.startswith(f"/zones/{ZONE}/dns_records/") and request.method == "DELETE":
            self.dns = [r for r in self.dns if r["id"] != path.rsplit("/", 1)[1]]
            return httpx.Response(200, json={"success": True, "result": {}})
        return httpx.Response(404, json={"success": False, "errors": [{"code": 7003}]})

    def hostnames(self):
        return [r.get("hostname") for r in self.config["ingress"]]


@pytest.fixture()
def aws():
    return Aws()


@pytest.fixture()
def cf():
    return FakeCloudflare()


def make_control(platform_settings, tmp_path, aws, cf, **updates):
    settings = platform_settings.model_copy(update={"product_profile": "control",
        "control_database_url": f"sqlite:///{tmp_path / 'control.db'}", "platform_tenant": "control-owner",
        "bootstrap_admin_username": "operator-admin", "bootstrap_admin_password": "Synthetic-Test-Password-123",
        "control_server_instance_id": INSTANCE, "control_signing_key": SecretStr(PRIVATE),
        "control_public_url": "https://control.example.test", "control_cloudflare_token": SecretStr(TOKEN),
        "control_cloudflare_account_id": ACCOUNT, "control_cloudflare_zone_id": ZONE,
        "control_cloudflare_tunnel_id": TUNNEL, **updates})
    client = TestClient(create_control_app(settings))
    client.__enter__()
    client.app.state.aws_client = lambda service: aws
    client.app.state.cloudflare_http = lambda: httpx.Client(transport=httpx.MockTransport(cf.handle))
    login = client.post("/v1/auth/login", json={"username": "operator-admin",
        "password": "Synthetic-Test-Password-123", "console": "admin"})
    client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
    return client


@pytest.fixture()
def control(platform_settings, tmp_path, aws, cf):
    client = make_control(platform_settings, tmp_path, aws, cf)
    yield client
    client.__exit__(None, None, None)


def subscribe(control, service, tenant=None, **terms):
    tenant = tenant or f"hospital-{service.replace('_', '-')}"
    org = control.post("/v1/control/organizations", json={"tenant_id": tenant, "name": "Synthetic hospital"}).json()
    today = date.today()
    body = {"organization_id": org["id"], "service": service, "starts_on": (today - timedelta(days=1)).isoformat(),
            "ends_on": (today + timedelta(days=30)).isoformat(), **terms}
    assert control.post("/v1/control/subscriptions", json=body).status_code == 201
    return org


def deploy(control, service="recovery", tag="v1.2.3"):
    return control.post(f"/v1/control/server/services/{service}/deploy", json={"tag": tag})


def advance(control, aws, status="Success"):
    """Every running action ends with `status`; the list asks AWS and moves the services on."""
    aws.status = status
    control.get("/v1/control/server/actions")
    aws.status = "InProgress"


def code_of(aws):
    return aws.sent[-1]["Parameters"]["code"][0]


def service(control, name):
    return next(s for s in control.get("/v1/control/server/status").json()["services"] if s["service"] == name)


def audit_text(control):
    with control.app.state.sessions() as db:
        return json.dumps([(a.actor, a.action, a.object_id, a.detail) for a in db.scalars(select(OperatorAudit))])


def run(control, aws, cf, name, tag="v1.2.3"):
    """Deploy a subscribed service through every step: provision, enrollment, routes, deploy."""
    assert deploy(control, name, tag).status_code == 202
    assert control.post("/v1/control/enroll", json={"code": code_of(aws)}).status_code == 200
    advance(control, aws)  # provision ends: routes, then the deploy is sent
    advance(control, aws)  # the deploy ends
    assert service(control, name)["state"] == "running"


def test_a_service_nobody_subscribes_to_is_not_deployed(control, aws):
    answer = deploy(control, "recovery")
    assert answer.status_code == 409 and answer.json()["error"]["code"] == "no_subscription"
    org = subscribe(control, "recovery", status="suspended")
    assert deploy(control, "recovery").status_code == 409
    subscribe(control, "recovery", tenant="hospital-old", starts_on="2025-01-01", ends_on="2025-12-31")
    assert deploy(control, "recovery").status_code == 409  # ended
    control.put(f"/v1/control/organizations/{org['id']}", json={"status": "suspended", "reason": "Unpaid invoices here"})
    subscribe(control, "insights")
    assert deploy(control, "recovery").status_code == 409 and aws.sent == []
    assert service(control, "recovery")["subscribed"] is False and service(control, "insights")["subscribed"] is True


@pytest.mark.parametrize("path,body", [
    ("/v1/control/server/services/billing/deploy", {"tag": "v1.2.3"}),
    ("/v1/control/server/services/prior-auth/deploy", {"tag": "v1.2.3"}),
    ("/v1/control/server/services/demo/deploy", {"tag": "v1.2.3"}),
    ("/v1/control/server/services/recovery;id/deploy", {"tag": "v1.2.3"}),
    ("/v1/control/server/services/recovery/deploy", {"tag": "main"}),
    ("/v1/control/server/services/recovery/deploy", {"tag": "v1.2.3;id"}),
    ("/v1/control/server/services/recovery/deploy", {"tag": "v1.2.3", "code": "A" * 32}),
    ("/v1/control/server/services/recovery/deploy", {}),
    ("/v1/control/server/services/demo/retire", {}),
    ("/v1/control/server/services/gateway/retire", {}),
    ("/v1/control/server/actions", {"deployment": "recovery", "action": "provision"}),
    ("/v1/control/server/actions", {"deployment": "recovery", "action": "retire"}),
    ("/v1/control/server/actions", {"deployment": "demo", "action": "restart", "code": "A" * 32}),
    ("/v1/control/enroll", {"code": "short"}),
    ("/v1/control/enroll", {"code": "A" * 31 + ";"}),
    ("/v1/control/enroll", {"code": "A" * 33}),
])
def test_bad_names_tags_and_codes_are_refused_before_aws(control, aws, cf, path, body):
    subscribe(control, "recovery")
    answer = control.post(path, json=body)
    assert answer.status_code in (404, 422), (path, body, answer.status_code)
    assert aws.sent == [] and cf.requests == []


def test_a_service_deploys_through_provision_enrollment_routes_and_its_release(control, aws, cf):
    subscribe(control, "recovery")
    answer = deploy(control, "recovery", "v1.2.3")
    assert answer.status_code == 202 and answer.json()["state"] == "deploying"
    (provision,) = aws.sent
    code = code_of(aws)
    assert re.fullmatch(r"[A-Za-z0-9_-]{32}", code)
    # the SSM parameters carry the one-time code and nothing secret: no key, no product secret
    assert provision["Parameters"] == {"action": ["provision"], "deployment": ["recovery"], "tag": [""], "code": [code]}
    assert provision["DocumentName"] == "teriaq-server-action" and provision["InstanceIds"] == [INSTANCE]
    settings = control.app.state.settings
    for secret in (secret_value(settings.hash_secret), secret_value(settings.jwt_secret), PRIVATE, TOKEN):
        assert secret not in json.dumps(provision)
    assert service(control, "recovery")["step"] == "provision"
    # the server exchanges the code over HTTPS for the deployment's agent identity, once
    enrolled = control.post("/v1/control/enroll", json={"code": code})
    assert enrolled.status_code == 200
    body = enrolled.json()
    assert body["agent_url"] == "https://control.example.test/v1/control/ingest" and body["public_key"] == PUBLIC
    assert body["agent_key"].startswith("tq_agent_")
    again = control.post("/v1/control/enroll", json={"code": code})
    assert again.status_code == 401 and again.json()["error"]["code"] == "enrollment_refused"
    with control.app.state.sessions() as db:
        node = db.scalar(select(Deployment).where(Deployment.product == "recovery"))
        assert node.enabled and node.key_hash == digest(secret_value(settings.hash_secret), "control", "agent", body["agent_key"])
        assert node.console_url == "https://recovery.teriaqhealth.com" and node.environment == "production"
    # provision ends: the hostname's route and DNS record, every other one kept, then the release is deployed
    advance(control, aws)
    assert cf.hostnames() == ["demo.teriaqhealth.com", "app.teriaqhealth.com", "recovery.teriaqhealth.com", None]
    assert cf.config["ingress"][2] == {"hostname": "recovery.teriaqhealth.com", "service": "http://localhost:8211"}
    assert cf.config["warp-routing"] == {"enabled": False}
    added = [r for r in cf.dns if r["name"] == "recovery.teriaqhealth.com"]
    assert added and added[0]["content"] == f"{TUNNEL}.cfargotunnel.com" and added[0]["proxied"] is True
    assert {r["id"] for r in cf.dns} >= {"d-demo", "d-mail"}
    assert aws.sent[-1]["Parameters"] == {"action": ["deploy"], "deployment": ["recovery"], "tag": ["v1.2.3"]}
    assert service(control, "recovery")["step"] == "deploy"
    advance(control, aws)
    status = control.get("/v1/control/server/status").json()
    recovery = next(s for s in status["services"] if s["service"] == "recovery")
    assert recovery["state"] == "running" and recovery["tag"] == "v1.2.3" and recovery["manual"] is None
    assert "recovery" in [d["name"] for d in status["deployments"]]  # the five actions may name it now
    actions = [a[1] for a in json.loads(audit_text(control))]
    for expected in ("service_deploy_requested", "deployment_enrolled", "service_route_added", "service_running"):
        assert expected in actions, expected


def test_the_enrollment_code_expires_is_single_use_and_never_appears_in_logs_or_the_audit(control, aws, caplog):
    caplog.set_level(logging.DEBUG)
    subscribe(control, "insights")
    deploy(control, "insights")
    code = code_of(aws)
    with control.app.state.sessions.begin() as db:
        db.execute(update(Enrollment).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    late = control.post("/v1/control/enroll", json={"code": code})
    assert late.status_code == 401 and late.json()["error"]["code"] == "enrollment_refused"
    unknown = control.post("/v1/control/enroll", json={"code": "Z" * 32})
    assert unknown.status_code == 401 and unknown.text.replace("Z" * 32, "") == unknown.text
    # a failed provision lets the owner deploy again, with a new code; the old one stays dead
    advance(control, aws, "Failed")
    assert service(control, "insights")["state"] == "failed"
    assert deploy(control, "insights").status_code == 202
    fresh = code_of(aws)
    assert fresh != code and control.post("/v1/control/enroll", json={"code": code}).status_code == 401
    key = control.post("/v1/control/enroll", json={"code": fresh}).json()["agent_key"]
    text = audit_text(control) + control.get("/v1/control/server/actions").text + control.get("/v1/control/audit").text
    for secret in (code, fresh, key):
        assert secret not in text and secret not in caplog.text
    with control.app.state.sessions() as db:
        rows = db.scalars(select(Enrollment)).all()
        assert len(rows) == 2 and all(len(r.code_hash) == 64 for r in rows)
        assert fresh not in str([vars(r) for r in rows]) and hashlib.sha256(fresh.encode()).hexdigest() not in str(
            [vars(r) for r in rows])
        assert fresh not in str([vars(r) for r in db.scalars(select(ServerAction))])
    # the first code ran out of time; the second deploy also put an end to it before its use
    reasons = [a[3].get("reason") for a in json.loads(audit_text(control)) if a[1] == "enrollment_refused"]
    assert reasons == ["expired", "expired"]
    used = control.post("/v1/control/enroll", json={"code": fresh})
    assert used.status_code == 401
    assert [a[3].get("reason") for a in json.loads(audit_text(control)) if a[1] == "enrollment_refused"][-1] == "used"


def test_retiring_takes_away_only_its_own_route_and_dns_record(control, aws, cf):
    subscribe(control, "recovery")
    run(control, aws, cf, "recovery")
    answer = control.post("/v1/control/server/services/recovery/retire")
    assert answer.status_code == 202 and aws.sent[-1]["Parameters"] == {"action": ["retire"], "deployment": ["recovery"],
                                                                       "tag": [""]}
    assert service(control, "recovery")["state"] == "retiring"
    advance(control, aws)
    assert service(control, "recovery")["state"] == "retired"
    assert cf.hostnames() == ["demo.teriaqhealth.com", "app.teriaqhealth.com", None]
    assert [r["id"] for r in cf.dns] == ["d-demo", "d-mail"]
    with control.app.state.sessions() as db:
        assert db.scalar(select(Deployment).where(Deployment.product == "recovery")).enabled is False
    # it can come back later, enrolled again, on the same Deployment row
    run(control, aws, cf, "recovery", "v1.3.0")
    with control.app.state.sessions() as db:
        assert len(db.scalars(select(Deployment).where(Deployment.product == "recovery")).all()) == 1


def test_the_three_apis_share_the_gateway_route_until_the_last_one_retires(control, aws, cf):
    for name in ("prior_auth", "claims"):
        subscribe(control, name)
        run(control, aws, cf, name)
    api = [r for r in cf.config["ingress"] if r.get("hostname") == "api.teriaqhealth.com"]
    assert api == [{"hostname": "api.teriaqhealth.com", "service": "http://localhost:8190"}]
    assert len([r for r in cf.dns if r["name"] == "api.teriaqhealth.com"]) == 1
    control.post("/v1/control/server/services/prior_auth/retire")
    advance(control, aws)
    assert "api.teriaqhealth.com" in cf.hostnames()  # claims still answers there
    control.post("/v1/control/server/services/claims/retire")
    advance(control, aws)
    assert "api.teriaqhealth.com" not in cf.hostnames() and cf.hostnames()[-1] is None
    assert not [r for r in cf.dns if r["name"] == "api.teriaqhealth.com"]


def test_without_a_cloudflare_token_control_shows_the_exact_manual_steps(platform_settings, tmp_path, aws, cf):
    control = make_control(platform_settings, tmp_path, aws, cf, control_cloudflare_token=SecretStr(""))
    try:
        subscribe(control, "insights")
        run(control, aws, cf, "insights")
        assert cf.requests == []
        assert service(control, "insights")["manual"] == {"action": "add", "hostname": "insights.teriaqhealth.com",
                                                         "origin": "http://localhost:8212", "tunnel": "teriaq-app"}
        control.post("/v1/control/server/services/insights/retire")
        advance(control, aws)
        assert service(control, "insights")["manual"]["action"] == "remove"
    finally:
        control.__exit__(None, None, None)


def test_a_cloudflare_refusal_stops_the_deploy_and_keeps_the_token_out(control, aws, cf, caplog):
    caplog.set_level(logging.DEBUG)
    subscribe(control, "recovery")
    deploy(control, "recovery")
    cf.fail = (403, 10000)
    advance(control, aws)
    state = service(control, "recovery")
    assert state["state"] == "failed" and state["error"] == "cloudflare_http_403_10000"
    assert [s["Parameters"]["action"] for s in aws.sent] == [["provision"]]  # no deploy after a failed route
    assert TOKEN not in audit_text(control) and TOKEN not in caplog.text


def test_one_step_at_a_time_per_service(control, aws, cf):
    subscribe(control, "recovery")
    assert deploy(control, "recovery").status_code == 202
    busy = deploy(control, "recovery")
    assert busy.status_code == 409 and busy.json()["error"]["code"] == "service_busy"
    retire = control.post("/v1/control/server/services/recovery/retire")
    assert retire.status_code == 409 and retire.json()["error"]["code"] == "service_not_running"
    other = control.post("/v1/control/server/services/claims/retire")
    assert other.status_code == 409
    assert len(aws.sent) == 1


@pytest.mark.parametrize("method,path", [("post", "/v1/control/server/services/recovery/deploy"),
                                         ("post", "/v1/control/server/services/recovery/retire")])
def test_only_the_owner_deploys_or_retires(control, aws, method, path):
    subscribe(control, "recovery")
    secret = secret_value(control.app.state.settings.jwt_secret)
    other = create_token(secret, "operator-admin", "other", "admin", console="admin")
    viewer = create_token(secret, "someone", "control-owner", "viewer", console="app")
    for headers in ({"Authorization": ""}, {"Authorization": "Bearer " + other}, {"Authorization": "Bearer " + viewer}):
        answer = getattr(control, method)(path, headers=headers, json={"tag": "v1.2.3"})
        assert answer.status_code in {401, 403}, (headers, answer.status_code)
    assert aws.sent == []


def test_enrollment_is_limited_per_address(control):
    answers = [control.post("/v1/control/enroll", json={"code": "Q" * 32}).status_code for _ in range(12)]
    assert answers[:10] == [401] * 10 and answers[10:] == [429, 429]
