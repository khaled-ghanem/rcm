"""API keys for hospital systems: made and revoked by an admin, used in the `X-API-Key` header.

A key is `tq_live_` + 32 random characters, shown once; the database keeps its HMAC (with the deployment's hash
secret), a prefix to recognise it, the role it acts with, and when it was last used. A key may call only the machine
endpoints (`MACHINE_PATHS`): scoring a request, checking a claim, looking up SBS codes, and `/v1/me`. Lookups are
cached for a minute, so a revoked key stops working within that minute on every worker.
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime

from fastapi import Depends, FastAPI, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from rcm.admin import network
from rcm.api.security import ROLES, ApiError, User, clear_key_cache, key_hash, require_role
from rcm.db.models import ApiKey, AuditLog, Site
from rcm.jsonutil import json_safe

PREFIX = "tq_live_"


class KeyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    role: str = Field(default="operator", pattern="^(viewer|operator)$")  # a key never administers
    site_id: int | None = None  # a branch: when the hospital checks networks, the key works from its ranges only


def _row(row: ApiKey) -> dict:
    return json_safe({"id": row.id, "name": row.name, "prefix": row.prefix, "role": row.role, "created_by": row.created_by,
                      "created_at": row.created_at, "last_used_at": row.last_used_at, "revoked_at": row.revoked_at,
                      "site_id": row.site_id})


def register_api_key_routes(app: FastAPI) -> None:
    @app.get("/v1/admin/api-keys")
    def list_keys(request: Request, user: User = Depends(require_role("admin"))):
        with request.app.state.sessions() as db:
            rows = db.scalars(select(ApiKey).where(ApiKey.tenant_id == user.tenant_id).order_by(ApiKey.id.desc())).all()
            return {"keys": [_row(r) for r in rows]}

    @app.post("/v1/admin/api-keys", status_code=201)
    def create_key(body: KeyIn, request: Request, user: User = Depends(require_role("admin"))):
        """The key is in this answer only; keep it in the hospital system's secret store."""
        assert body.role in ROLES
        key = PREFIX + secrets.token_urlsafe(24)
        with request.app.state.sessions() as db:
            if body.site_id is not None:
                site = db.get(Site, body.site_id)
                if site is None or site.tenant_id != user.tenant_id or not site.active:
                    raise ApiError(422, "invalid_site", "That branch is not one of this hospital's")
            row = ApiKey(tenant_id=user.tenant_id, name=body.name, prefix=key[:12], role=body.role,
                         key_hash=key_hash(key, request.app.state.settings.hash_secret), created_by=user.user_id,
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
        clear_key_cache()  # this worker stops accepting it at once; others within a minute
        network.clear_cache()
