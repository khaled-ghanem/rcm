"""Control issues organizations, per-service subscriptions and API keys: owner only, audited, keys shown once."""

import hashlib
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from rcm.config.settings import secret_value
from rcm.control.app import create_control_app
from rcm.control.models import ControlApiKey, OperatorAudit
from rcm.platform.identity import create_token

NEW_ROUTES = [("get", "/v1/control/organizations"), ("post", "/v1/control/organizations"),
              ("put", "/v1/control/organizations/00000000-0000-0000-0000-000000000000"),
              ("get", "/v1/control/subscriptions"), ("post", "/v1/control/subscriptions"),
              ("put", "/v1/control/subscriptions/00000000-0000-0000-0000-000000000000"),
              ("get", "/v1/control/api-keys"), ("post", "/v1/control/api-keys"),
              ("post", "/v1/control/api-keys/00000000-0000-0000-0000-000000000000/revoke")]


@pytest.fixture()
def control(platform_settings, tmp_path):
    settings = platform_settings.model_copy(update={"product_profile": "control",
        "control_database_url": f"sqlite:///{tmp_path / 'control.db'}", "platform_tenant": "control-owner",
        "bootstrap_admin_username": "operator-admin", "bootstrap_admin_password": "Synthetic-Test-Password-123"})
    app = create_control_app(settings)
    with TestClient(app) as client:
        login = client.post("/v1/auth/login", json={"username": "operator-admin",
            "password": "Synthetic-Test-Password-123", "console": "admin"})
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        yield client


def organization(control, tenant="hospital-a"):
    made = control.post("/v1/control/organizations", json={"tenant_id": tenant, "name": "Synthetic hospital"})
    assert made.status_code == 201, made.text
    return made.json()


def subscription(control, org, service="prior_auth", **terms):
    today = date.today()
    body = {"organization_id": org["id"], "service": service, "starts_on": (today - timedelta(days=1)).isoformat(),
            "ends_on": (today + timedelta(days=365)).isoformat(), "monthly_limit": 1000, **terms}
    made = control.post("/v1/control/subscriptions", json=body)
    assert made.status_code == 201, made.text
    return made.json()


def test_the_owner_issues_a_key_once_and_control_keeps_only_its_hash(control):
    org = organization(control)
    subscription(control, org)
    made = control.post("/v1/control/api-keys", json={"organization_id": org["id"], "service": "prior_auth",
                                                      "name": "Hospital HIS"})
    assert made.status_code == 201, made.text
    key = made.json()["key"]
    assert key.startswith("tq_pa_") and len(key) == len("tq_pa_") + 32 and made.json()["prefix"] == key[:12]
    listed = control.get("/v1/control/api-keys").text
    assert key not in listed and hashlib.sha256(key.encode()).hexdigest() not in listed
    with control.app.state.sessions() as db:
        row = db.scalar(select(ControlApiKey))
        assert row.sha256 == hashlib.sha256(key.encode()).hexdigest()
        actions = [a.action for a in db.scalars(select(OperatorAudit).order_by(OperatorAudit.id))]
    assert actions[-3:] == ["organization_created", "subscription_created", "api_key_issued"]
    assert key not in str(control.get("/v1/control/audit").json())


def test_a_key_needs_a_usable_subscription_and_a_bounded_expiry(control):
    org = organization(control)
    body = {"organization_id": org["id"], "service": "claims", "name": "HIS"}
    assert control.post("/v1/control/api-keys", json=body).json()["error"]["code"] == "subscription_required"
    sub = subscription(control, org, "claims", status="suspended")
    assert control.post("/v1/control/api-keys", json=body).status_code == 409
    terms = {k: v for k, v in sub.items() if k not in {"id", "organization_id", "service", "updated_at"}}
    updated = control.put(f"/v1/control/subscriptions/{sub['id']}",
                          json={**terms, "status": "active", "reason": "Contract signed for claims"})
    assert updated.status_code == 200 and updated.json()["status"] == "active"
    far = (datetime.now(UTC) + timedelta(days=400)).isoformat()
    assert control.post("/v1/control/api-keys", json={**body, "expires_at": far}).status_code == 422
    assert control.post("/v1/control/api-keys", json={**body, "service": "recovery"}).status_code == 422
    assert control.post("/v1/control/api-keys", json=body).status_code == 201


def test_revoking_is_audited_with_its_reason_and_duplicates_are_refused(control):
    org = organization(control)
    assert control.post("/v1/control/organizations", json={"tenant_id": "hospital-a", "name": "Again"}).status_code == 409
    subscription(control, org)
    again = {"organization_id": org["id"], "service": "prior_auth", "starts_on": "2026-01-01", "ends_on": "2026-12-31"}
    assert control.post("/v1/control/subscriptions", json=again).status_code == 409
    key = control.post("/v1/control/api-keys", json={"organization_id": org["id"], "service": "prior_auth",
                                                     "name": "HIS"}).json()
    assert control.post(f"/v1/control/api-keys/{key['id']}/revoke", json={"reason": "short"}).status_code == 422
    revoked = control.post(f"/v1/control/api-keys/{key['id']}/revoke", json={"reason": "The HIS vendor was replaced"})
    assert revoked.status_code == 200 and revoked.json()["revoked_at"]
    with control.app.state.sessions() as db:
        entry = db.scalar(select(OperatorAudit).where(OperatorAudit.action == "api_key_revoked"))
        assert entry.detail["reason"] == "The HIS vendor was replaced" and entry.detail["prefix"] == key["prefix"]
    suspended = control.put(f"/v1/control/organizations/{org['id']}",
                            json={"status": "suspended", "reason": "Unpaid invoices"})
    assert suspended.json()["status"] == "suspended"


@pytest.mark.parametrize("method,path", NEW_ROUTES)
def test_only_the_owner_reaches_the_new_routes(control, method, path):
    other = create_token(secret_value(control.app.state.settings.jwt_secret), "operator-admin", "other", "admin", console="admin")
    for headers in ({"Authorization": ""}, {"Authorization": "Bearer " + other}):
        kwargs = {"json": {}} if method in {"post", "put"} else {}
        answer = getattr(control, method)(path, headers=headers, **kwargs)
        assert answer.status_code in {401, 403}, (headers, answer.status_code)
