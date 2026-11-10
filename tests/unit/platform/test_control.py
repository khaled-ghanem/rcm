import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select

from rcm.config.settings import secret_value
from rcm.control.app import create_control_app
from rcm.control.models import Customer, Invoice, Notification
from rcm.control.notifications import deliver
from rcm.control.schemas import PaymentIn
from rcm.control.service import record_payment
from rcm.platform.errors import ApiError
from rcm.platform.identity import create_token


@pytest.fixture()
def control(platform_settings, tmp_path):
    settings = platform_settings.model_copy(update={"product_profile": "control",
        "control_database_url": f"sqlite:///{tmp_path / 'control.db'}", "platform_tenant": "control-owner",
        "bootstrap_admin_username": "operator-admin", "bootstrap_admin_password": "Synthetic-Test-Password-123"})
    app = create_control_app(settings)
    with TestClient(app) as client:
        login = client.post("/v1/auth/login", json={"username": "operator-admin",
            "password": "Synthetic-Test-Password-123", "console": "admin"})
        assert login.status_code == 200
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        yield client


def node(control):
    result = control.post("/v1/control/deployments", json={"name": "Test hospital service", "environment": "production",
                                                         "product": "prior_auth", "region": "unverified"})
    assert result.status_code == 201
    return result.json()


def report(**updates):
    at = datetime.now(UTC)
    body = {"event_id": str(uuid.uuid4()), "observed_at": at.isoformat(), "api_ready": True,
        "release": "test-release", "period": at.strftime("%Y-%m"),
        "host": {"cpu_percent": 5, "memory_percent": 20, "disk_percent": 30, "disk_free_bytes": 1024},
        "database": {"reachable": True, "size_bytes": 1000},
        "backup": {"state": "completed", "last_success": at.isoformat(), "last_restore_verified": at.isoformat(), "replica_copies": 1},
        "customers": [{"tenant_id": "hospital", "name": "Test hospital", "kind": "hospital", "members": 3,
            "subscriptions": [{"service": "prior_auth", "state": "active", "ends_on": (at + timedelta(days=30)).date().isoformat()}],
            "usage": [{"service": "prior_auth", "used": 20, "reserved": 2, "completed_requests": 5, "monthly_limit": 100}]}]}
    return {**body, **updates}


def ingest(control, deployment, body=None):
    return control.post("/v1/control/ingest", headers={"X-Control-Agent-Key": deployment["agent_key"]}, json=body or report())


def test_control_has_a_separate_schema_and_no_patient_routes(control):
    names = inspect(control.app.state.sessions.kw["bind"]).get_table_names()
    assert "claims" not in names and "clinical_dictation_encounters" not in names and "api_usage_operations" not in names
    assert "control_invoices" in names
    for path in ("/v1/recovery/triage", "/v1/claims", "/v1/owner/tenants", "/v1/privacy/requests"):
        assert control.get(path).status_code == 404
    assert control.post("/v1/score", json={}).status_code == 404
    assert control.get("/v1/me").json()["platform_owner"] is True


def test_operator_authentication_and_mfa_are_required(control):
    assert control.get("/v1/control/overview", headers={"Authorization": ""}).status_code == 401
    other = create_token(secret_value(control.app.state.settings.jwt_secret), "operator-admin", "other", "admin", console="admin")
    assert control.get("/v1/control/overview", headers={"Authorization": "Bearer " + other}).status_code in {401, 403}
    control.app.state.settings.mfa_required = True
    login = control.post("/v1/auth/login", json={"username": "operator-admin", "password": "Synthetic-Test-Password-123", "console": "admin"})
    assert login.status_code == 200 and login.json()["mfa"] == "enroll"
    assert "access_token" not in login.json()
    assert control.get("/v1/control/overview", headers={"Authorization": "Bearer " + login.json()["mfa_token"]}).status_code == 401


def test_telemetry_is_scoped_deduplicated_and_rejects_extra_patient_fields(control):
    deployment = node(control)
    body = report()
    assert ingest(control, deployment, body).status_code == 200
    assert ingest(control, deployment, body).json()["duplicate"] is True
    rows = control.get("/v1/control/customers").json()["customers"]
    assert len(rows) == 1 and rows[0]["usage"]["services"][0]["used"] == 20
    bad = ingest(control, deployment, {**report(), "patient_id": "SYNTHETIC-PRIVATE-VALUE"})
    assert bad.status_code == 422 and "SYNTHETIC-PRIVATE-VALUE" not in bad.text
    rotated = control.post(f"/v1/control/deployments/{deployment['id']}/rotate-key").json()
    assert ingest(control, deployment).status_code == 401
    assert ingest(control, {**deployment, **rotated}).status_code == 200
    listing = control.get("/v1/control/overview").json()
    assert deployment["agent_key"] not in str(listing) and "key_hash" not in str(listing)


def test_alert_acknowledgement_does_not_resolve_a_failure_but_recovery_does(control):
    deployment = node(control)
    broken = report(database={"reachable": False, "size_bytes": 0})
    assert ingest(control, deployment, broken).status_code == 200
    alerts = control.get("/v1/control/overview").json()["alerts"]
    alert = next(a for a in alerts if a["code"] == "database_unavailable")
    assert control.post("/v1/control/alerts/acknowledge", json={"fingerprint": alert["fingerprint"]}).status_code == 200
    assert any(a["code"] == "database_unavailable" for a in control.get("/v1/control/overview").json()["alerts"])
    assert ingest(control, deployment, report()).status_code == 200
    assert not any(a["code"] == "database_unavailable" for a in control.get("/v1/control/overview").json()["alerts"])


def test_stale_reports_are_not_overwritten_by_late_packets(control):
    deployment = node(control)
    newest = report(database={"reachable": False, "size_bytes": 2})
    assert ingest(control, deployment, newest).status_code == 200
    older = report(observed_at=(datetime.now(UTC) - timedelta(minutes=1)).isoformat())
    assert ingest(control, deployment, older).json()["out_of_order"] is True
    state = control.get("/v1/control/overview").json()["deployments"][0]
    assert state["snapshot"]["database"]["reachable"] is False


def test_money_separates_contracts_invoices_cash_refunds_and_costs(control):
    deployment = node(control)
    ingest(control, deployment)
    customer = control.get("/v1/control/customers").json()["customers"][0]["id"]
    today = datetime.now(UTC).date()
    period = today.strftime("%Y-%m")
    contract = control.post("/v1/control/contracts", json={"customer_id": customer, "reference": "CONTRACT-1", "monthly_minor": 100000,
        "starts_on": today.isoformat(), "ends_on": (today + timedelta(days=365)).isoformat()})
    assert contract.status_code == 201
    invoice = control.post("/v1/control/invoices", json={"customer_id": customer, "number": "INV-1", "period": period,
        "amount_minor": 100000, "due_on": today.isoformat(), "description": "Monthly license"})
    assert invoice.status_code == 201
    identifier = invoice.json()["id"]
    payment = {"reference": "BANK-001", "amount_minor": 60000, "kind": "payment", "paid_on": today.isoformat()}
    assert control.post(f"/v1/control/invoices/{identifier}/payments", json=payment).status_code == 200
    assert control.post(f"/v1/control/invoices/{identifier}/payments", json=payment).json()["collected_minor"] == 60000
    overpay = {**payment, "reference": "BANK-002", "amount_minor": 50000}
    assert control.post(f"/v1/control/invoices/{identifier}/payments", json=overpay).status_code == 409
    assert control.post(f"/v1/control/invoices/{identifier}/payments", json={**payment, "reference": "REFUND-1", "amount_minor": 10000, "kind": "refund"}).status_code == 200
    assert control.post("/v1/control/costs", json={"period": period, "category": "hosting", "amount_minor": 5000, "reference": "HOST-1"}).status_code == 201
    money = control.get("/v1/control/finance").json()["summary"]
    assert money["contracted_mrr_minor"] == 100000 and money["invoiced_minor"] == 100000
    assert money["collected_minor"] == 50000 and money["outstanding_minor"] == 50000
    assert money["net_cash_minor"] == 45000


def test_concurrent_payments_cannot_overpay_or_double_count(control):
    deployment = node(control)
    ingest(control, deployment)
    factory = control.app.state.sessions
    with factory.begin() as db:
        customer = db.scalar(select(Customer))
        invoice = Invoice(customer_id=customer.id, number="CONCURRENT", period="2026-11", amount_minor=100,
                          due_on=datetime.now(UTC).date(), description="Test", created_by="owner")
        db.add(invoice)
        db.flush()
        identifier = invoice.id
    def pay(index):
        try:
            return record_payment(factory, identifier, PaymentIn(reference=f"bank-{index}", amount_minor=60,
                paid_on=datetime.now(UTC).date()), "owner")
        except ApiError as exc:
            assert exc.status_code == 409
            return None
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(pay, range(4)))
    assert len([r for r in results if r]) == 1
    with factory() as db:
        assert db.get(Invoice, identifier).collected_minor == 60


def test_notification_failures_retry_without_falsely_marking_delivery(control):
    factory = control.app.state.sessions
    with factory.begin() as db:
        item = Notification(fingerprint="test:failure", payload={"code": "database_unavailable"})
        db.add(item)
        db.flush()
        identifier = item.id
    missing = deliver(factory, "")
    assert missing == {"configured": False, "sent": 0}
    at = datetime.now(UTC)
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(500))) as http:
        assert deliver(factory, "https://alerts.example.invalid/receive", http, at)["sent"] == 0
    with factory() as db:
        assert db.get(Notification, identifier).state == "pending"
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200))) as http:
        assert deliver(factory, "https://alerts.example.invalid/receive", http, at + timedelta(minutes=5))["sent"] == 1
    with factory() as db:
        assert db.get(Notification, identifier).state == "sent"


def test_quota_alert_handles_a_report_without_an_explicit_usage_month(control):
    deployment = node(control)
    body = report()
    body["customers"][0]["usage"][0]["used"] = 90
    assert ingest(control, deployment, body).status_code == 200
    alerts = control.get("/v1/control/overview").json()["alerts"]
    assert any(row["code"] == "api_quota" for row in alerts)
    body = report()
    assert ingest(control, deployment, body).status_code == 200
    assert not any(row["code"] == "api_quota" for row in control.get("/v1/control/overview").json()["alerts"])


def test_usage_months_are_kept_and_financial_corrections_are_audited(control):
    deployment = node(control)
    body = report()
    body["customers"][0]["usage"][0]["period"] = "2026-10"
    assert ingest(control, deployment, body).status_code == 200
    historic = control.get("/v1/control/usage?period=2026-10").json()["usage"]
    assert len(historic) == 1 and historic[0]["used"] == 20
    body = report()
    assert ingest(control, deployment, body).status_code == 200
    assert control.get("/v1/control/usage?period=2026-10").json()["usage"][0]["used"] == 20
    expense = control.post("/v1/control/costs", json={"period": body["period"], "category": "hosting", "amount_minor": 1000, "reference": "cost-correction"})
    assert expense.status_code == 201
    assert control.post(f"/v1/control/costs/{expense.json()['id']}/void", json={"reason": "Correct duplicate expense"}).status_code == 200
    assert control.get(f"/v1/control/finance?period={body['period']}").json()["summary"]["recorded_costs_minor"] == 0
    assert any(e["action"] == "cost_voided" for e in control.get("/v1/control/audit").json()["events"])


def test_exhausted_notifications_can_be_requeued_without_sql_or_changing_the_event_identity(control):
    with control.app.state.sessions.begin() as db:
        failed = Notification(fingerprint="synthetic-outage", payload={"code": "api_unavailable"},
            state="failed", attempts=10, next_attempt=datetime.now(UTC))
        db.add(failed)
        db.flush()
        identifier = failed.id
    response = control.post("/v1/control/notifications/retry-failed", json={"reason": "Receiver fixed after synthetic outage"})
    assert response.status_code == 200 and response.json()["requeued"] == 1
    with control.app.state.sessions() as db:
        row = db.get(Notification, identifier)
        assert row.state == "pending" and row.attempts == 0
    assert any(e["action"] == "notification_retry_requested" for e in control.get("/v1/control/audit").json()["events"])


def test_past_the_plan_raises_a_monthly_overage_alert_and_past_105_percent_a_critical_one(control):
    deployment = node(control)
    body = report()
    body["customers"][0]["usage"] = [{"service": "documentation", "used": 103, "reserved": 0, "completed_requests": 50,
                                      "monthly_limit": 100, "overage": 3}]
    assert ingest(control, deployment, body).status_code == 200
    alerts = {row["code"]: row for row in control.get("/v1/control/overview").json()["alerts"]}
    assert alerts["monthly_overage"]["severity"] == "warning" and "api_quota" not in alerts
    body = report()
    body["customers"][0]["usage"] = [{"service": "documentation", "used": 105, "reserved": 1, "completed_requests": 51,
                                      "monthly_limit": 100, "overage": 5}]
    assert ingest(control, deployment, body).status_code == 200
    alerts = {row["code"]: row for row in control.get("/v1/control/overview").json()["alerts"]}
    assert alerts["monthly_overage"]["severity"] == "critical"
    assert ingest(control, deployment, report()).status_code == 200  # back under the plan: the alert resolves
    assert "monthly_overage" not in {row["code"] for row in control.get("/v1/control/overview").json()["alerts"]}
