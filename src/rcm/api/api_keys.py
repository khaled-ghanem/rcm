"""API keys for hospital systems, used in the `X-API-Key` header.

On the three API services keys come from Teriaq Control (`tq_pa_`, `tq_cl_`, `tq_doc_`; their SHA-256 arrives with the
entitlement snapshot, rcm.platform.operations.entitlements); the operator can revoke one here in an emergency. On the
suite an organization's admin still makes `tq_live_` keys: shown once, kept as an HMAC with the deployment's hash
secret. A key may call only the machine endpoints (`MACHINE_PATHS`). Authorization reads the live key record, so a
revocation takes effect on the next request on every worker.
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import Depends, FastAPI, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from rcm.admin import network
from rcm.config.settings import secret_value
from rcm.db.models import ApiKey, AuditLog, Site
from rcm.jsonutil import json_safe
from rcm.platform.errors import ApiError
from rcm.platform.identity import ROLES, User, clear_key_cache, key_hash, require_owner, require_role
from rcm.platform.metering.models import UsagePlan
from rcm.platform.metering.service import utc
from rcm.subscriptions.access import tenant_access

PREFIX = "tq_live_"


class KeyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    role: str = Field(default="operator", pattern="^(viewer|operator)$")  # a key never administers
    site_id: int | None = None  # a branch: when the hospital checks networks, the key works from its ranges only
    services: list[Literal["prior_auth", "claims", "documentation"]] | None = Field(default=None, max_length=3)
    expires_at: datetime | None = None
    provider_id: str | None = Field(default=None, min_length=1, max_length=100)


class RevokeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=8, max_length=300)


def _row(row: ApiKey) -> dict:
    return json_safe({"id": row.id, "name": row.name, "prefix": row.prefix, "role": row.role, "created_by": row.created_by,
                      "created_at": row.created_at, "last_used_at": row.last_used_at, "revoked_at": row.revoked_at,
                      "site_id": row.site_id, "services": row.services, "expires_at": row.expires_at,
                      "provider_id": row.provider_id})


def register_api_key_routes(app: FastAPI) -> None:
    @app.get("/v1/admin/api-keys")
    def list_keys(request: Request, user: User = Depends(require_role("admin"))):
        with request.app.state.sessions() as db:
            rows = db.scalars(select(ApiKey).where(ApiKey.tenant_id == user.tenant_id).order_by(ApiKey.id.desc())).all()
            return {"keys": [_row(r) for r in rows]}

    @app.post("/v1/admin/api-keys", status_code=201)
    def create_key(body: KeyIn, request: Request, user: User = Depends(require_role("admin"))):
        """The key is in this answer only; keep it in the hospital system's secret store. On the three API services
        keys come from Teriaq Control only (MASTER_PLAN step 2.3): none is issued here."""
        assert body.role in ROLES
        from rcm.config.settings import API_PROFILES

        if request.app.state.settings.product_profile in API_PROFILES:
            raise ApiError(403, "keys_from_control", "Keys for this service are issued by Teriaq")
        key = PREFIX + secrets.token_urlsafe(24)
        with request.app.state.sessions() as db:
            settings = request.app.state.settings
            from rcm.config.settings import PROFILE_SERVICES

            entitled = tenant_access(db, user.tenant_id, allow_legacy=settings.product_profile == "suite"
                                     or settings.env != "prod")
            available = {s for s, a in entitled.items() if a.usable} & PROFILE_SERVICES[settings.product_profile]
            scopes = sorted(set(body.services)) if body.services is not None else sorted(
                available & {"prior_auth", "claims", "documentation"})
            if not scopes or any(s not in available for s in scopes):
                raise ApiError(403, "api_key_scope", "A key may only use services licensed to this organization")
            expires = utc(body.expires_at) if body.expires_at else datetime.now(UTC) + timedelta(days=90)
            if expires <= datetime.now(UTC) or expires > datetime.now(UTC) + timedelta(days=366):
                raise ApiError(422, "api_key_expiry", "Choose an expiry in the next 366 days")
            registered = {p.provider_id for p in db.scalars(select(UsagePlan).where(
                UsagePlan.tenant_id == user.tenant_id, UsagePlan.service.in_(scopes))) if p.provider_id}
            provider = body.provider_id or (next(iter(registered)) if len(registered) == 1 else None)
            if registered and registered != {provider}:
                raise ApiError(403, "api_provider", "The provider must match this organization's registered API license")
            if body.site_id is not None:
                site = db.get(Site, body.site_id)
                if site is None or site.tenant_id != user.tenant_id or not site.active:
                    raise ApiError(422, "invalid_site", "That branch is not one of this hospital's")
            row = ApiKey(tenant_id=user.tenant_id, name=body.name, prefix=key[:12], role=body.role,
                         services=scopes, expires_at=expires, provider_id=provider,
                         key_hash=key_hash(key, secret_value(request.app.state.settings.hash_secret)), created_by=user.user_id,
                         site_id=body.site_id)
            db.add(row)
            db.flush()
            db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="api_key_created", object_type="api_key",
                            object_id=str(row.id)))
            db.commit()
            return {**_row(row), "key": key}

    @app.delete("/v1/admin/api-keys/{key_id}", status_code=204)
    def revoke_key(key_id: int, request: Request, user: User = Depends(require_role("admin"))):
        with request.app.state.sessions() as db:
            row = db.get(ApiKey, key_id)
            if row is None or row.tenant_id != user.tenant_id:
                raise ApiError(404, "not_found", "API key not found")
            if row.revoked_at is None:
                row.revoked_at = datetime.now(UTC)
                db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="api_key_revoked",
                                object_type="api_key", object_id=str(key_id)))
                db.commit()
        clear_key_cache()
        network.clear_cache()

    @app.post("/v1/owner/tenants/{tenant_id}/api-keys/{prefix}/revoke")
    def revoke_locally(tenant_id: str, prefix: str, body: RevokeIn, request: Request,
                       user: User = Depends(require_owner)):
        """An emergency: Teriaq's operator revokes a key on this deployment at once, without waiting for Control.
        The revocation stays whatever later snapshots say; it is audited with its reason and reported to Control."""
        with request.app.state.sessions() as db:
            rows = db.scalars(select(ApiKey).where(ApiKey.tenant_id == tenant_id, ApiKey.prefix == prefix)).all()
            if not rows:
                raise ApiError(404, "not_found", "API key not found")
            if len(rows) > 1:
                raise ApiError(409, "ambiguous_prefix", "Several keys share this prefix; revoke them in Control")
            row = rows[0]
            if row.revoked_at is None:
                row.revoked_at = datetime.now(UTC)
            db.add(AuditLog(tenant_id=tenant_id, user_id=f"teriaq:{user.user_id}", action="api_key_revoked_locally",
                            object_type="api_key", object_id=str(row.id), detail={"prefix": prefix,
                                                                                  "reason": body.reason}))
            db.commit()
        clear_key_cache()
        return {"revoked": True, "prefix": prefix}
