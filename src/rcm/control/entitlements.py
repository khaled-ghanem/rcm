"""Organizations, per-service subscriptions and API keys, issued here and pulled by each product deployment.

Every change is a row of Control's own audit; the newest of those rows is the snapshot version, so a deployment can
tell a newer snapshot from an older one without a separate counter. The deployments pull their slice (rcm.control.pull).

Each Control database also carries a random epoch, made once. A database restored from a backup goes back to lower
versions, so the restore steps renew the epoch (`python -m rcm.control.entitlements --new-epoch --reason ...`,
docs/OPERATIONS.md): a deployment accepts a lower version only from a new epoch, audits it, and keeps every revocation
it already holds.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import Depends, FastAPI, Query, Request
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from rcm.api.errors import ApiError
from rcm.api.security import User
from rcm.config.settings import KEY_PREFIXES, secret_value
from rcm.control.models import ControlApiKey, OperatorAudit, Organization, ServiceSubscription
from rcm.control.schemas import (
    ApiKeyIn,
    OrganizationIn,
    OrganizationUpdate,
    ReasonIn,
    SubscriptionIn,
    SubscriptionUpdate,
)
from rcm.control.service import audit
from rcm.db.models import PlatformSetting
from rcm.jsonutil import json_safe
from rcm.platform.identity import require_owner
from rcm.platform.metering.service import utc
from rcm.platform.sql import insert_for

ACTIONS = ("organization_created", "organization_updated", "subscription_created", "subscription_updated",
           "api_key_issued", "api_key_revoked")
USABLE = ("trial", "active")
KEY_DAYS, KEY_MAX_DAYS = 90, 366


def new_api_key(service: str) -> tuple[str, str, str]:
    """(key, its SHA-256 hex, the prefix shown in lists). The key itself is returned once and never stored."""
    key = KEY_PREFIXES[service] + secrets.token_urlsafe(24)  # 32 random URL-safe characters
    return key, hashlib.sha256(key.encode()).hexdigest(), key[:12]


EPOCH = "control_epoch"


def epoch(db) -> str:
    """This Control database's epoch, made the first time it is asked for (concurrent first pulls agree on one)."""
    db.execute(insert_for(db, PlatformSetting).values(key=EPOCH, value={"epoch": secrets.token_hex(16)},
                                                      updated_by="system").on_conflict_do_nothing())
    return str(db.get(PlatformSetting, EPOCH).value["epoch"])


def new_epoch(db, actor: str, reason: str) -> str:
    """A fresh epoch after a restore, so the deployments accept this database's lower versions (audited)."""
    value = secrets.token_hex(16)
    row = db.get(PlatformSetting, EPOCH)
    if row is None:
        db.add(PlatformSetting(key=EPOCH, value={"epoch": value}, updated_by=actor))
    else:
        row.value, row.updated_by = {"epoch": value}, actor
    audit(db, actor, "epoch_renewed", EPOCH, {"reason": reason})
    return value


def main(argv: list[str] | None = None) -> None:
    import argparse

    from rcm.config import get_settings
    from rcm.control.config import control_settings
    from rcm.control.schemas import ReasonIn
    from rcm.db.session import create_schema, make_engine, make_session_factory

    parser = argparse.ArgumentParser(description="Renew Control's epoch after restoring its database from a backup")
    parser.add_argument("--new-epoch", action="store_true", required=True)
    parser.add_argument("--reason", required=True)
    args = parser.parse_args(argv)
    settings = control_settings(get_settings())
    reason = ReasonIn(reason=args.reason).reason
    engine = make_engine(secret_value(settings.database_url))
    try:
        create_schema(engine, scope="control")
        with make_session_factory(engine).begin() as db:
            new_epoch(db, "bootstrap:restore", reason)
    finally:
        engine.dispose()
    print("A new epoch is set; the deployments will accept this database's snapshots at their next pull.")


def version(db) -> int:
    return int(db.scalar(select(func.max(OperatorAudit.id)).where(OperatorAudit.action.in_(ACTIONS))) or 0)


def _organization(row: Organization) -> dict:
    return json_safe({"id": row.id, "tenant_id": row.tenant_id, "name": row.name, "kind": row.kind,
                      "status": row.status, "created_at": row.created_at})


def _subscription(row: ServiceSubscription) -> dict:
    return json_safe({c: getattr(row, c) for c in ("id", "organization_id", "service", "plan", "status", "starts_on",
                      "ends_on", "grace_days", "seats", "sites_limit", "per_minute", "monthly_limit", "max_lines",
                      "provider_id", "updated_at")})


def _key(row: ControlApiKey) -> dict:
    # never the hash: the list shows the prefix a person can match against the hospital system's configuration
    return json_safe({"id": row.id, "organization_id": row.organization_id, "service": row.service, "name": row.name,
                      "prefix": row.prefix, "role": row.role, "expires_at": row.expires_at,
                      "revoked_at": row.revoked_at, "provider_id": row.provider_id, "created_by": row.created_by,
                      "created_at": row.created_at})


def register_entitlement_routes(app: FastAPI) -> None:
    def sessions(request: Request):
        return request.app.state.sessions

    @app.get("/v1/control/organizations")
    def organizations(request: Request, user: User = Depends(require_owner)):
        with sessions(request)() as db:
            return {"organizations": [_organization(o) for o in db.scalars(
                select(Organization).order_by(Organization.name))]}

    @app.post("/v1/control/organizations", status_code=201)
    def create_organization(body: OrganizationIn, request: Request, user: User = Depends(require_owner)):
        try:
            with sessions(request).begin() as db:
                row = Organization(**body.model_dump())
                db.add(row)
                db.flush()
                audit(db, user.user_id, "organization_created", row.id, {"tenant_id": row.tenant_id})
                return _organization(row)
        except IntegrityError:
            raise ApiError(409, "duplicate_organization", "An organization with this tenant id exists") from None

    @app.put("/v1/control/organizations/{organization_id}")
    def update_organization(organization_id: UUID, body: OrganizationUpdate, request: Request,
                            user: User = Depends(require_owner)):
        with sessions(request).begin() as db:
            row = db.get(Organization, str(organization_id))
            if row is None:
                raise ApiError(404, "not_found", "Organization not found")
            changed = body.model_dump(exclude={"reason"}, exclude_none=True)
            for name, value in changed.items():
                setattr(row, name, value)
            audit(db, user.user_id, "organization_updated", row.id, {"changed": sorted(changed), "reason": body.reason})
            return _organization(row)

    @app.get("/v1/control/subscriptions")
    def subscriptions(request: Request, organization_id: UUID | None = Query(default=None),
                      user: User = Depends(require_owner)):
        with sessions(request)() as db:
            query = select(ServiceSubscription).order_by(ServiceSubscription.organization_id, ServiceSubscription.service)
            if organization_id is not None:
                query = query.where(ServiceSubscription.organization_id == str(organization_id))
            return {"subscriptions": [_subscription(s) for s in db.scalars(query)]}

    @app.post("/v1/control/subscriptions", status_code=201)
    def create_subscription(body: SubscriptionIn, request: Request, user: User = Depends(require_owner)):
        try:
            with sessions(request).begin() as db:
                if db.get(Organization, str(body.organization_id)) is None:
                    raise ApiError(404, "not_found", "Organization not found")
                row = ServiceSubscription(**{**body.model_dump(), "organization_id": str(body.organization_id)})
                db.add(row)
                db.flush()
                audit(db, user.user_id, "subscription_created", row.id, {"service": row.service, "status": row.status})
                return _subscription(row)
        except IntegrityError:
            raise ApiError(409, "duplicate_subscription", "This organization already has this service") from None

    @app.put("/v1/control/subscriptions/{subscription_id}")
    def update_subscription(subscription_id: UUID, body: SubscriptionUpdate, request: Request,
                            user: User = Depends(require_owner)):
        with sessions(request).begin() as db:
            row = db.get(ServiceSubscription, str(subscription_id))
            if row is None:
                raise ApiError(404, "not_found", "Subscription not found")
            terms = body.model_dump(exclude={"reason"})
            changed = sorted(name for name, value in terms.items() if getattr(row, name) != value)
            for name, value in terms.items():
                setattr(row, name, value)
            audit(db, user.user_id, "subscription_updated", row.id, {"changed": changed, "reason": body.reason})
            return _subscription(row)

    @app.get("/v1/control/api-keys")
    def api_keys(request: Request, organization_id: UUID | None = Query(default=None),
                 user: User = Depends(require_owner)):
        with sessions(request)() as db:
            query = select(ControlApiKey).order_by(ControlApiKey.created_at.desc())
            if organization_id is not None:
                query = query.where(ControlApiKey.organization_id == str(organization_id))
            return {"keys": [_key(k) for k in db.scalars(query)]}

    @app.post("/v1/control/api-keys", status_code=201)
    def issue_key(body: ApiKeyIn, request: Request, user: User = Depends(require_owner)):
        """The key is in this answer only; give it to the hospital system's secret store."""
        now = datetime.now(UTC)
        expires = utc(body.expires_at) if body.expires_at else now + timedelta(days=KEY_DAYS)
        if expires <= now or expires > now + timedelta(days=KEY_MAX_DAYS):
            raise ApiError(422, "api_key_expiry", "Choose an expiry in the next 366 days")
        with sessions(request).begin() as db:
            organization = db.get(Organization, str(body.organization_id))
            if organization is None:
                raise ApiError(404, "not_found", "Organization not found")
            subscription = db.scalar(select(ServiceSubscription).where(
                ServiceSubscription.organization_id == organization.id, ServiceSubscription.service == body.service))
            if subscription is None or subscription.status not in USABLE:
                raise ApiError(409, "subscription_required", "The organization has no usable subscription to this service")
            key, hashed, prefix = new_api_key(body.service)
            row = ControlApiKey(organization_id=organization.id, service=body.service, name=body.name, prefix=prefix,
                                sha256=hashed, role=body.role, expires_at=expires,
                                provider_id=subscription.provider_id, created_by=user.user_id)
            db.add(row)
            db.flush()
            audit(db, user.user_id, "api_key_issued", row.id, {"service": row.service, "prefix": prefix})
            return {**_key(row), "key": key}

    @app.post("/v1/control/api-keys/{key_id}/revoke")
    def revoke_key(key_id: UUID, body: ReasonIn, request: Request, user: User = Depends(require_owner)):
        with sessions(request).begin() as db:
            row = db.get(ControlApiKey, str(key_id))
            if row is None:
                raise ApiError(404, "not_found", "API key not found")
            if row.revoked_at is None:
                row.revoked_at = datetime.now(UTC)
                audit(db, user.user_id, "api_key_revoked", row.id, {"prefix": row.prefix, "reason": body.reason})
            return _key(row)


if __name__ == "__main__":
    main()
