"""The pulls: each product deployment fetches its own service's slice, the demo its demo keys, signed with Control's key.

The deployment authenticates with its agent key (the one it reports with). The answer is the canonical JSON text of
the snapshot and its signature; the deployment verifies both before applying anything
(rcm.platform.operations.entitlements, rcm.platform.operations.demo_keys). Hashes of keys travel, never keys. Control
never calls into a product.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from fastapi import FastAPI, Header, Request
from sqlalchemy import select

from rcm.config.settings import KEY_PREFIXES, SERVICE_PROFILES, secret_value
from rcm.control.demo_keys import demo_version
from rcm.control.entitlements import epoch, version
from rcm.control.keys import sign
from rcm.control.models import (
    ControlApiKey,
    ControlDemoInvite,
    Deployment,
    EntitlementPull,
    Organization,
    ServiceSubscription,
)
from rcm.platform.errors import ApiError
from rcm.platform.metering.service import digest, utc


def _date(value) -> str | None:
    return value.isoformat() if value is not None else None


def _moment(value) -> str | None:
    return utc(value).isoformat() if value is not None else None


def snapshot(db, service: str, deployment_id: str, at: datetime) -> dict:
    """Everything one service's deployment needs to enforce: its organizations, their subscription, its keys."""
    rows = db.execute(select(ServiceSubscription, Organization).join(
        Organization, Organization.id == ServiceSubscription.organization_id).where(
        ServiceSubscription.service == service).order_by(Organization.tenant_id)).all()
    keys = db.execute(select(ControlApiKey, Organization).join(
        Organization, Organization.id == ControlApiKey.organization_id).where(
        ControlApiKey.service == service).order_by(ControlApiKey.created_at)).all() if service in KEY_PREFIXES else []
    return {
        "format": 2, "service": service, "deployment_id": deployment_id, "version": version(db), "epoch": epoch(db),
        "issued_at": at.isoformat(),
        "organizations": [{"tenant_id": o.tenant_id, "name": o.name, "kind": o.kind, "status": o.status}
                          for _, o in rows],
        "subscriptions": [{"tenant_id": o.tenant_id, "plan": s.plan, "status": s.status,
                           "starts_on": _date(s.starts_on), "ends_on": _date(s.ends_on), "grace_days": s.grace_days,
                           "seats": s.seats, "sites_limit": s.sites_limit, "per_minute": s.per_minute,
                           "monthly_limit": s.monthly_limit, "max_lines": s.max_lines, "provider_id": s.provider_id}
                          for s, o in rows],
        "keys": [{"tenant_id": o.tenant_id, "name": k.name, "prefix": k.prefix, "sha256": k.sha256, "role": k.role,
                  "expires_at": _moment(k.expires_at), "revoked_at": _moment(k.revoked_at),
                  "provider_id": k.provider_id} for k, o in keys],
    }


DEMO = "demo"  # the "service" a demo snapshot names: it can never pass for a service's entitlements


def demo_snapshot(db, deployment_id: str, at: datetime) -> dict:
    """The demo keys the demo deployment enforces: hashes, never keys. Its own version (the demo-key audit rows)."""
    rows = db.scalars(select(ControlDemoInvite).order_by(ControlDemoInvite.created_at)).all()
    return {
        "format": 2, "kind": "demo_keys", "service": DEMO, "deployment_id": deployment_id,
        "version": demo_version(db), "epoch": epoch(db), "issued_at": at.isoformat(),
        "keys": [{"name": r.name, "organization": r.organization, "email": r.email, "prefix": r.prefix,
                  "sha256": r.sha256, "expires_at": _moment(r.expires_at), "revoked_at": _moment(r.revoked_at)}
                 for r in rows],
    }


def canonical(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _agent(db, settings, header: str) -> Deployment:
    """The enabled deployment this agent key belongs to; 401 otherwise."""
    if not header or len(header) > 200:
        raise ApiError(401, "agent_unauthorized", "Invalid deployment credential")
    node = db.scalar(select(Deployment).where(
        Deployment.key_hash == digest(secret_value(settings.hash_secret), "control", "agent", header),
        Deployment.enabled.is_(True)))
    if node is None:
        raise ApiError(401, "agent_unauthorized", "Invalid deployment credential")
    return node


def _signed(settings, payload: dict) -> dict:
    private = settings.control_signing_key.get_secret_value()
    if not private:
        raise ApiError(503, "signing_key_missing", "Control has no signing key")
    body = canonical(payload)
    return {"payload": body.decode(), "signature": sign(body, private)}


def _record(db, node: Deployment, at: datetime, version: int) -> None:
    pull = db.get(EntitlementPull, node.id)
    if pull is None:
        db.add(EntitlementPull(deployment_id=node.id, pulled_at=at, version=version))
    else:
        pull.pulled_at, pull.version = at, version


def register_pull_route(app: FastAPI) -> None:
    @app.get("/v1/control/entitlements")
    def entitlements(request: Request, x_control_agent_key: str = Header(default="")):
        """The calling deployment's own service, signed. Authenticated by the deployment's agent key."""
        settings = request.app.state.settings
        at = datetime.now(UTC)
        with request.app.state.sessions.begin() as db:
            node = _agent(db, settings, x_control_agent_key)
            if node.product not in SERVICE_PROFILES:
                raise ApiError(409, "no_service_profile", "Only a single-service deployment pulls entitlements")
            payload = snapshot(db, node.product, node.id, at)
            answer = _signed(settings, payload)
            _record(db, node, at, payload["version"])
        return answer

    @app.get("/v1/control/demo-keys")
    def demo_keys(request: Request, x_control_agent_key: str = Header(default="")):
        """The demo keys, signed, for the deployment registered as the demo (a suite deployment, environment demo)."""
        settings = request.app.state.settings
        at = datetime.now(UTC)
        with request.app.state.sessions.begin() as db:
            node = _agent(db, settings, x_control_agent_key)
            if node.product != "suite" or node.environment != "demo":
                raise ApiError(409, "no_demo_deployment", "Only the demo deployment pulls demo keys")
            payload = demo_snapshot(db, node.id, at)
            answer = _signed(settings, payload)
            _record(db, node, at, payload["version"])
        return answer
