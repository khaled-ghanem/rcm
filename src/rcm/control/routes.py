"""Owner-only management and a separate credential for each deployment's strict telemetry ingestion."""

from __future__ import annotations

import secrets
from datetime import UTC, datetime
from uuid import UUID

from fastapi import Body, Depends, FastAPI, Header, Query, Request
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from rcm.config.settings import secret_value
from rcm.control import alerts
from rcm.control.data import register_data_routes
from rcm.control.demo_keys import register_demo_key_routes
from rcm.control.deploys import register_deploy_routes
from rcm.control.entitlements import register_entitlement_routes
from rcm.control.models import (
    Alert,
    Contract,
    Cost,
    Customer,
    CustomerUsage,
    Deployment,
    EntitlementPull,
    Invoice,
    Notification,
    OperatorAudit,
    Receipt,
)
from rcm.control.pull import register_pull_route
from rcm.control.schemas import ContractIn, CostIn, DeploymentIn, InvoiceIn, PaymentIn, ReasonIn
from rcm.control.server import register_server_routes
from rcm.control.service import audit, finances, public_invoice, record_payment, register_deployment
from rcm.jsonutil import json_safe
from rcm.platform.errors import ApiError
from rcm.platform.identity import User, require_owner
from rcm.platform.metering.service import digest, utc
from rcm.platform.operations.report import Heartbeat


def node_public(node: Deployment, at: datetime | None = None, pulled_at: datetime | None = None) -> dict:
    """`pulled_at`: the deployment's last entitlement pull (rcm.control.pull), None when it never pulled."""
    at = at or datetime.now(UTC)
    return json_safe({"id": node.id, "name": node.name, "environment": node.environment, "product": node.product,
                      "region": node.region, "console_url": node.console_url, "key_prefix": node.key_prefix,
                      "enabled": node.enabled, "last_seen": node.last_seen, "observed_at": node.observed_at,
                      "stale": node.last_seen is None or (at - utc(node.last_seen)).total_seconds() > 300,
                      "snapshot": node.snapshot, "entitlements_pulled_at": pulled_at})


def register_routes(app: FastAPI) -> None:
    register_entitlement_routes(app)  # organizations, subscriptions, API keys (rcm.control.entitlements)
    register_demo_key_routes(app)  # the owner's demo keys (rcm.control.demo_keys)
    register_pull_route(app)  # each deployment's signed snapshot, the demo's keys (rcm.control.pull)
    register_server_routes(app)  # the main server through AWS: state, start, stop, five actions (rcm.control.server)
    register_deploy_routes(app)  # deploy and retire a service, its enrollment (rcm.control.deploys)
    register_data_routes(app)  # backups, restore drills, purge receipts (rcm.control.data)

    def sessions(request):
        return request.app.state.sessions

    def duplicate():
        return ApiError(409, "duplicate_reference", "This reference is already recorded")

    @app.get("/v1/control/overview")
    def overview(request: Request, period: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
                 user: User = Depends(require_owner)):
        period = period or datetime.now(UTC).strftime("%Y-%m")
        with sessions(request).begin() as db:
            alerts.evaluate(db)
            db.flush()
            nodes = db.scalars(select(Deployment).order_by(Deployment.name)).all()
            active_alerts = db.scalars(select(Alert).where(Alert.state == "open").order_by(Alert.last_seen.desc())).all()
            pulls = {p.deployment_id: p.pulled_at for p in db.scalars(select(EntitlementPull))}
            return {"finance": finances(db, period), "deployments": [node_public(n, pulled_at=pulls.get(n.id)) for n in nodes],
                    "customers": db.scalar(select(func.count()).select_from(Customer)) or 0,
                    "alerts": [json_safe({"fingerprint": a.fingerprint, "deployment_id": a.deployment_id,
                         "code": a.code, "severity": a.severity, "state": a.state, "first_seen": a.first_seen,
                         "last_seen": a.last_seen, "acknowledged_by": a.acknowledged_by, "detail": a.detail})
                               for a in active_alerts],
                    "notifications": {"configured": bool(secret_value(request.app.state.settings.control_webhook_url)),
                        "pending": db.scalar(select(func.count()).select_from(Notification).where(Notification.state != "sent")) or 0}}

    @app.get("/v1/control/customers")
    def customers(request: Request, user: User = Depends(require_owner)):
        with sessions(request)() as db:
            rows = db.scalars(select(Customer).order_by(Customer.name)).all()
            return {"customers": [json_safe({"id": c.id, "deployment_id": c.deployment_id, "tenant_id": c.tenant_id,
                "name": c.name, "kind": c.kind, "members": c.members, "subscriptions": c.subscriptions,
                "usage": c.usage, "privacy": c.privacy, "activation": c.activation, "seen_at": c.seen_at}) for c in rows]}

    @app.post("/v1/control/deployments", status_code=201)
    def create_deployment(body: DeploymentIn, request: Request, user: User = Depends(require_owner)):
        with sessions(request).begin() as db:
            row, key = register_deployment(db, body, secret_value(request.app.state.settings.hash_secret), user.user_id)
            return {**node_public(row), "agent_key": key}

    @app.post("/v1/control/deployments/{deployment_id}/rotate-key")
    def rotate(deployment_id: UUID, request: Request, body: ReasonIn | None = Body(default=None),
               user: User = Depends(require_owner)):
        key = "tq_agent_" + secrets.token_urlsafe(32)
        with sessions(request).begin() as db:
            row = db.get(Deployment, str(deployment_id))
            if row is None:
                raise ApiError(404, "not_found", "Deployment not found")
            row.key_hash = digest(secret_value(request.app.state.settings.hash_secret), "control", "agent", key)
            row.key_prefix = key[:16]
            audit(db, user.user_id, "agent_key_rotated", row.id, {"reason": body.reason} if body else {})
        return {"agent_key": key}

    @app.post("/v1/control/deployments/{deployment_id}/disable")
    def disable(deployment_id: UUID, body: ReasonIn, request: Request, user: User = Depends(require_owner)):
        with sessions(request).begin() as db:
            row = db.get(Deployment, str(deployment_id))
            if row is None:
                raise ApiError(404, "not_found", "Deployment not found")
            row.enabled = False
            audit(db, user.user_id, "deployment_disabled", row.id, {"reason": body.reason})
        return {"disabled": True}

    @app.post("/v1/control/ingest")
    def ingest(body: Heartbeat, request: Request, x_control_agent_key: str = Header(default="")):
        if not x_control_agent_key or len(x_control_agent_key) > 200:
            raise ApiError(401, "agent_unauthorized", "Invalid deployment credential")
        key_hash = digest(secret_value(request.app.state.settings.hash_secret), "control", "agent", x_control_agent_key)
        at, observed = datetime.now(UTC), utc(body.observed_at)
        if abs((at - observed).total_seconds()) > 300:
            raise ApiError(422, "telemetry_clock", "Deployment telemetry is outside the allowed clock window")
        try:
            with sessions(request).begin() as db:
                node = db.scalar(select(Deployment).where(Deployment.key_hash == key_hash, Deployment.enabled.is_(True)))
                if node is None:
                    raise ApiError(401, "agent_unauthorized", "Invalid deployment credential")
                db.add(Receipt(deployment_id=node.id, event_id=str(body.event_id)))
                db.flush()
                # An out-of-order packet must never replace a newer health or license snapshot.
                changed = db.execute(update(Deployment).where(Deployment.id == node.id,
                    (Deployment.observed_at.is_(None)) | (Deployment.observed_at < observed)).values(
                        observed_at=observed, last_seen=at, snapshot=body.model_dump(mode="json", exclude={"customers"}))
                                     .execution_options(synchronize_session=False))
                if changed.rowcount != 1:
                    return {"accepted": True, "out_of_order": True}
                db.refresh(node)
                for report in body.customers:
                    customer = db.scalar(select(Customer).where(Customer.deployment_id == node.id,
                                                               Customer.tenant_id == report.tenant_id))
                    if customer is None:
                        customer = Customer(deployment_id=node.id, tenant_id=report.tenant_id, name=report.name)
                        db.add(customer)
                    customer.name, customer.kind, customer.members = report.name, report.kind, report.members
                    customer.subscriptions = [s.model_dump(mode="json") for s in report.subscriptions]
                    customer.usage = {"period": body.period, "services": [s.model_dump(mode="json") for s in report.usage]}
                    customer.privacy = report.privacy.model_dump()
                    customer.activation = [a.model_dump(mode="json") for a in report.activation]
                    customer.seen_at = at
                    db.flush()
                    for usage in report.usage:
                        key = (customer.id, usage.period or body.period, usage.service)
                        historic = db.get(CustomerUsage, key)
                        if historic is None:
                            historic = CustomerUsage(customer_id=customer.id, period=key[1], service=usage.service,
                                used=usage.used, reserved=usage.reserved, completed_requests=usage.completed_requests,
                                monthly_limit=usage.monthly_limit, observed_at=observed)
                            db.add(historic)
                        else:
                            historic.used, historic.reserved = usage.used, usage.reserved
                            historic.completed_requests, historic.monthly_limit = usage.completed_requests, usage.monthly_limit
                            historic.observed_at = observed
                alerts.evaluate(db, at)
        except IntegrityError:
            with sessions(request)() as db:
                node = db.scalar(select(Deployment).where(Deployment.key_hash == key_hash, Deployment.enabled.is_(True)))
                if node and db.scalar(select(Receipt.id).where(Receipt.deployment_id == node.id,
                                                               Receipt.event_id == str(body.event_id))):
                    return {"accepted": True, "duplicate": True}
            raise ApiError(409, "telemetry_conflict", "Conflicting deployment report") from None
        return {"accepted": True}

    @app.post("/v1/control/alerts/acknowledge")
    def acknowledge(body: dict[str, str], request: Request, user: User = Depends(require_owner)):
        fingerprint = body.get("fingerprint", "")
        with sessions(request).begin() as db:
            row = db.get(Alert, fingerprint)
            if row is None:
                raise ApiError(404, "not_found", "Alert not found")
            row.acknowledged_by, row.acknowledged_at = user.user_id, datetime.now(UTC)
            audit(db, user.user_id, "alert_acknowledged", fingerprint)
        return {"acknowledged": True}

    @app.post("/v1/control/notifications/retry-failed")
    def retry_notifications(body: ReasonIn, request: Request, user: User = Depends(require_owner)):
        with sessions(request).begin() as db:
            changed = db.execute(update(Notification).where(Notification.state == "failed").values(
                state="pending", attempts=0, claimed_at=None, next_attempt=datetime.now(UTC)))
            count = int(changed.rowcount or 0)
            audit(db, user.user_id, "notification_retry_requested", "outbox", {"reason": body.reason, "count": count})
        return {"requeued": count}

    @app.get("/v1/control/finance")
    def finance(request: Request, period: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
                user: User = Depends(require_owner)):
        period = period or datetime.now(UTC).strftime("%Y-%m")
        with sessions(request)() as db:
            return {"summary": finances(db, period), "invoices": [public_invoice(i) for i in db.scalars(
                select(Invoice).order_by(Invoice.created_at.desc()).limit(500))],
                "contracts": [json_safe({"id": c.id, "customer_id": c.customer_id, "reference": c.reference,
                    "monthly_minor": c.monthly_minor, "starts_on": c.starts_on, "ends_on": c.ends_on,
                    "status": c.status, "reseller": c.reseller}) for c in db.scalars(select(Contract))],
                "costs": [json_safe({"id": c.id, "period": c.period, "category": c.category,
                    "amount_minor": c.amount_minor, "reference": c.reference, "deployment_id": c.deployment_id})
                          for c in db.scalars(select(Cost).where(Cost.period == period, Cost.state == "recorded"))]}

    @app.get("/v1/control/usage")
    def usage(request: Request, period: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
              user: User = Depends(require_owner)):
        period = period or datetime.now(UTC).strftime("%Y-%m")
        with sessions(request)() as db:
            rows = db.scalars(select(CustomerUsage).where(CustomerUsage.period == period)).all()
            return {"usage": [json_safe({"customer_id": r.customer_id, "period": r.period, "service": r.service,
                "used": r.used, "reserved": r.reserved, "completed_requests": r.completed_requests,
                "monthly_limit": r.monthly_limit, "observed_at": r.observed_at}) for r in rows]}

    @app.post("/v1/control/contracts/{contract_id}/cancel")
    def cancel_contract(contract_id: UUID, body: ReasonIn, request: Request, user: User = Depends(require_owner)):
        with sessions(request).begin() as db:
            row = db.get(Contract, str(contract_id))
            if row is None:
                raise ApiError(404, "not_found", "Contract not found")
            row.status = "cancelled"
            audit(db, user.user_id, "contract_cancelled", str(contract_id), {"reason": body.reason})
        return {"cancelled": True}

    @app.post("/v1/control/costs/{cost_id}/void")
    def void_cost(cost_id: UUID, body: ReasonIn, request: Request, user: User = Depends(require_owner)):
        with sessions(request).begin() as db:
            row = db.get(Cost, str(cost_id))
            if row is None:
                raise ApiError(404, "not_found", "Expense not found")
            row.state = "void"
            audit(db, user.user_id, "cost_voided", str(cost_id), {"reason": body.reason})
        return {"void": True}

    @app.post("/v1/control/contracts", status_code=201)
    def contract(body: ContractIn, request: Request, user: User = Depends(require_owner)):
        try:
            with sessions(request).begin() as db:
                if db.get(Customer, str(body.customer_id)) is None:
                    raise ApiError(404, "not_found", "Customer not found")
                row = Contract(**{**body.model_dump(), "customer_id": str(body.customer_id)})
                db.add(row)
                db.flush()
                audit(db, user.user_id, "contract_recorded", row.id, {"monthly_minor": body.monthly_minor})
                return {"id": row.id}
        except IntegrityError:
            raise duplicate() from None

    @app.post("/v1/control/invoices", status_code=201)
    def invoice(body: InvoiceIn, request: Request, user: User = Depends(require_owner)):
        try:
            with sessions(request).begin() as db:
                if db.get(Customer, str(body.customer_id)) is None:
                    raise ApiError(404, "not_found", "Customer not found")
                row = Invoice(**{**body.model_dump(), "customer_id": str(body.customer_id)}, created_by=user.user_id)
                db.add(row)
                db.flush()
                audit(db, user.user_id, "invoice_recorded", row.id, {"amount_minor": body.amount_minor})
                return public_invoice(row)
        except IntegrityError:
            raise duplicate() from None

    @app.post("/v1/control/invoices/{invoice_id}/payments")
    def payment(invoice_id: UUID, body: PaymentIn, request: Request, user: User = Depends(require_owner)):
        return record_payment(sessions(request), str(invoice_id), body, user.user_id)

    @app.post("/v1/control/invoices/{invoice_id}/void")
    def void(invoice_id: UUID, body: ReasonIn, request: Request, user: User = Depends(require_owner)):
        with sessions(request).begin() as db:
            changed = db.execute(update(Invoice).where(Invoice.id == str(invoice_id), Invoice.state == "issued",
                Invoice.collected_minor == 0).values(state="void"))
            if changed.rowcount != 1:
                raise ApiError(409, "invoice_state", "A collected or void invoice cannot be voided")
            audit(db, user.user_id, "invoice_voided", str(invoice_id), {"reason": body.reason})
        return {"void": True}

    @app.post("/v1/control/costs", status_code=201)
    def cost(body: CostIn, request: Request, user: User = Depends(require_owner)):
        try:
            with sessions(request).begin() as db:
                if body.deployment_id and db.get(Deployment, str(body.deployment_id)) is None:
                    raise ApiError(404, "not_found", "Deployment not found")
                row = Cost(**{**body.model_dump(), "deployment_id": str(body.deployment_id) if body.deployment_id else None},
                           recorded_by=user.user_id)
                db.add(row)
                db.flush()
                audit(db, user.user_id, "cost_recorded", row.id, {"amount_minor": body.amount_minor})
                return {"id": row.id}
        except IntegrityError:
            raise duplicate() from None

    @app.get("/v1/control/audit")
    def activity(request: Request, user: User = Depends(require_owner)):
        with sessions(request)() as db:
            rows = db.scalars(select(OperatorAudit).order_by(OperatorAudit.id.desc()).limit(200)).all()
            return {"events": [json_safe({"id": r.id, "actor": r.actor, "action": r.action,
                "object_id": r.object_id, "detail": r.detail, "occurred_at": r.occurred_at}) for r in rows]}
