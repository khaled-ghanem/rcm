"""Purging an organization from Control: its name typed again and a reason, refused while it still subscribes, sent as
purge-org with the tenant id only, and a receipt of counts that never holds a row's content."""

import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from rcm.config.settings import secret_value
from rcm.control.app import create_control_app
from rcm.control.models import OperatorAudit, PurgeReceipt
from rcm.platform.identity import create_token

INSTANCE = "i-016f35b58bffb5e84"
RECEIPT = {"kind": "purge", "tenant": "hospital-a", "dry_run": False, "tables": {"claims": 3, "tenants": 1}, "rows": 4,
           "files": {"found": 2, "removed": 2, "failed": 0},
           "backups": [{"name": "backup-20261110.bin", "made": "2026-11-10", "ages_out": "2026-11-24"}],
           "host_backups": [{"name": "rcm-20261110T000000Z.db", "time": 1789000000}], "keep": 14}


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
        "control_server_instance_id": INSTANCE, "control_server_deployments": "demo,insights"})
    with TestClient(create_control_app(settings)) as client:
        client.app.state.aws_client = lambda service: aws
        login = client.post("/v1/auth/login", json={"username": "operator-admin",
            "password": "Synthetic-Test-Password-123", "console": "admin"})
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        client.post("/v1/control/organizations", json={"tenant_id": "hospital-a", "name": "Al Noor Hospital"})
        yield client


def purge(control, **body):
    return control.post("/v1/control/server/purges", json={"deployment": "demo", "tenant_id": "hospital-a",
                        "organization_name": "Al Noor Hospital", "reason": "The X-ray report was delivered", **body})


def finish(control, aws, output, status="Success"):
    aws.output, aws.status = output, status
    control.get("/v1/control/server/actions")


def receipts(control):
    return control.get("/v1/control/server/purges").json()["receipts"]


@pytest.mark.parametrize("body,code", [
    ({"organization_name": "Al Noor"}, "name_mismatch"),
    ({"organization_name": "Another Hospital"}, "name_mismatch"),
    ({"reason": "short"}, "validation_error"),
    ({"tenant_id": "Hospital-A"}, "validation_error"),
    ({"tenant_id": "hospital-a;id"}, "validation_error"),
    ({"tenant_id": "hospital-z"}, "not_found"),
    ({"deployment": "recovery"}, "unknown_deployment"),
    ({"deployment": "../demo"}, "validation_error"),
    ({"rows": "DELETE FROM claims"}, "validation_error"),
])
def test_a_purge_is_refused_before_aws_without_the_name_a_reason_or_a_known_organization(control, aws, body, code):
    answer = purge(control, **body)
    assert answer.status_code in (404, 422) and answer.json()["error"]["code"] == code, answer.text
    assert aws.sent == [] and receipts(control) == []


def test_a_purge_waits_until_the_organization_no_longer_subscribes_to_the_service(control, aws):
    org = control.get("/v1/control/organizations").json()["organizations"][0]
    today = date.today()
    control.post("/v1/control/subscriptions", json={"organization_id": org["id"], "service": "insights",
                 "starts_on": (today - timedelta(days=1)).isoformat(), "ends_on": (today + timedelta(days=30)).isoformat()})
    answer = purge(control, deployment="insights")
    assert answer.status_code == 409 and answer.json()["error"]["code"] == "subscription_active" and aws.sent == []


def test_a_purge_sends_the_tenant_only_and_keeps_a_receipt_of_counts(control, aws):
    made = purge(control, organization_name="  al noor hospital ")
    assert made.status_code == 202 and made.json()["status"] == "running"
    assert aws.sent[0]["Parameters"] == {"action": ["purge-org"], "deployment": ["demo"], "tag": [""],
                                         "tenant": ["hospital-a"]}
    finish(control, aws, "dry run: 4 rows in 2 tables, 2 files\npurged: 4 rows\nRESULT " + json.dumps(RECEIPT))
    (row,) = receipts(control)
    assert row["status"] == "done" and row["tables"] == {"claims": 3, "tenants": 1} and row["rows"] == 4
    assert row["files"] == {"found": 2, "removed": 2, "failed": 0}
    assert row["backups"] == RECEIPT["backups"] and row["host_backups"] == RECEIPT["host_backups"]
    assert row["organization_name"] == "Al Noor Hospital" and row["reason"] == "The X-ray report was delivered"
    assert row["requested_by"] == "operator-admin" and row["completed_at"]
    with control.app.state.sessions() as db:
        actions = {a.action: a.detail for a in db.scalars(select(OperatorAudit))}
    assert actions["organization_purge_requested"] == {"deployment": "demo", "tenant_id": "hospital-a",
                                                      "reason": "The X-ray report was delivered"}
    assert actions["organization_purged"]["rows"] == 4 and actions["organization_purged"]["backups_holding"] == 2


@pytest.mark.parametrize("bad", [
    {**RECEIPT, "tables": {"claims": "Ahmad Ali, MRN 123"}},
    {**RECEIPT, "tables": {"Ahmad Ali MRN 123": 3}},
    {**RECEIPT, "tenant": "hospital-b"},
    {**RECEIPT, "dry_run": True},
    {**RECEIPT, "backups": [{"name": "b", "made": "yesterday", "ages_out": "2026-11-24"}]},
    {**RECEIPT, "files": {"found": 2, "removed": "all"}},
])
def test_an_unreadable_receipt_keeps_nothing_of_it(control, aws, bad):
    purge(control)
    finish(control, aws, "RESULT " + json.dumps(bad))
    (row,) = receipts(control)
    assert row["status"] == "failed" and row["tables"] == {} and row["rows"] == 0
    assert "Ahmad" not in json.dumps(receipts(control)) and "Ahmad" not in control.get("/v1/control/audit").text


def test_a_failed_purge_is_kept_as_failed(control, aws):
    purge(control)
    finish(control, aws, "refused: the organization is under a retention hold", status="Failed")
    (row,) = receipts(control)
    assert row["status"] == "failed"
    with control.app.state.sessions() as db:
        failed = db.scalar(select(OperatorAudit).where(OperatorAudit.action == "organization_purge_failed"))
        assert failed.detail == {"deployment": "demo", "tenant_id": "hospital-a", "status": "failed", "receipt": False}
        assert db.scalar(select(PurgeReceipt)).completed_at is not None


@pytest.mark.parametrize("method,path", [("post", "/v1/control/server/purges"), ("get", "/v1/control/server/purges")])
def test_only_the_owner_purges_or_reads_receipts(control, aws, method, path):
    secret = secret_value(control.app.state.settings.jwt_secret)
    for token in (create_token(secret, "operator-admin", "other", "admin", console="admin"),
                  create_token(secret, "someone", "control-owner", "viewer", console="app")):
        kwargs = {"json": {"deployment": "demo", "tenant_id": "hospital-a", "organization_name": "Al Noor Hospital",
                           "reason": "The X-ray report was delivered"}} if method == "post" else {}
        answer = getattr(control, method)(path, headers={"Authorization": "Bearer " + token}, **kwargs)
        assert answer.status_code in {401, 403}
    assert aws.sent == []
