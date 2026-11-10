"""The entitlement pull: each product deployment fetches its own service's slice, signed with Control's Ed25519 key.

The deployment authenticates with its agent key (the one it reports with). The answer is the canonical JSON text of
the snapshot and its signature; the deployment verifies both before applying anything
(rcm.platform.operations.entitlements). Hashes of API keys travel, never keys. Control never calls into a product.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from fastapi import FastAPI, Header, Request
from sqlalchemy import select

from rcm.config.settings import KEY_PREFIXES, SERVICE_PROFILES, secret_value
from rcm.control.entitlements import epoch, version
from rcm.control.keys import sign
from rcm.control.models import ControlApiKey, Deployment, EntitlementPull, Organization, ServiceSubscription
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


def canonical(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def register_pull_route(app: FastAPI) -> None:
    @app.get("/v1/control/entitlements")
    def entitlements(request: Request, x_control_agent_key: str = Header(default="")):
        """The calling deployment's own service, signed. Authenticated by the deployment's agent key."""
        settings = request.app.state.settings
        if not x_control_agent_key or len(x_control_agent_key) > 200:
            raise ApiError(401, "agent_unauthorized", "Invalid deployment credential")
        key_hash = digest(secret_value(settings.hash_secret), "control", "agent", x_control_agent_key)
        at = datetime.now(UTC)
        with request.app.state.sessions.begin() as db:
            node = db.scalar(select(Deployment).where(Deployment.key_hash == key_hash, Deployment.enabled.is_(True)))
            if node is None:
                raise ApiError(401, "agent_unauthorized", "Invalid deployment credential")
            if node.product not in SERVICE_PROFILES:
                raise ApiError(409, "no_service_profile", "Only a single-service deployment pulls entitlements")
            private = settings.control_signing_key.get_secret_value()
            if not private:
                raise ApiError(503, "signing_key_missing", "Control has no signing key")
            payload = snapshot(db, node.product, node.id, at)
            pull = db.get(EntitlementPull, node.id)
            if pull is None:
                db.add(EntitlementPull(deployment_id=node.id, pulled_at=at, version=payload["version"]))
            else:
                pull.pulled_at, pull.version = at, payload["version"]
        body = canonical(payload)
        return {"payload": body.decode(), "signature": sign(body, private)}
