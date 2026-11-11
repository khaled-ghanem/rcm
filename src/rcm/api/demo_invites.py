"""Demo keys: after the introductory meeting the admin gives a prospect a key that opens the synthetic demo.

The public "try the demo" door is gone: a visitor books a meeting (the booking page), meets the founder, and then gets
a key from the admin console (`/v1/admin/demo-invites`). The key is `tq_demo_` + random characters, shown once; the
database keeps its HMAC, who it is for and when it expires. `POST /v1/auth/demo {key}` (auth_routes) turns a valid key
into a session in `settings.demo_tenant`, never longer than the key has left.

When the demo pulls its keys from Control (rcm.platform.operations.demo_keys) the owner issues and revokes them there:
the routes below answer 409 `managed_by_control` for POST and DELETE, GET stays. A key made in Control is kept as the
SHA-256 of the key (Control's rule, no shared secret); a key made here before is kept as an HMAC. A typed key is
looked up by both, so each kind keeps working until it expires or is revoked.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import Depends, FastAPI, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from rcm.config.settings import secret_value
from rcm.db.models import AuditLog, DemoInvite
from rcm.jsonutil import json_safe
from rcm.platform.errors import ApiError
from rcm.platform.hashing import hash_identifier
from rcm.platform.identity import User, require_role
from rcm.platform.operations.demo_keys import pulls, refuse_if_managed

PREFIX = "tq_demo_"


class InviteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    organization: str = Field(default="", max_length=150)
    email: str = Field(default="", max_length=200)
    days: int | None = Field(default=None, ge=1, le=60)


def invite_hash(key: str, secret: str) -> str:
    return hash_identifier(key.strip(), f"{secret}:demo-key")


def invite_hashes(key: str, secret: str) -> tuple[str, str]:
    """What a typed key may be stored as: the deployment's HMAC (a key made here) or its SHA-256 (made in Control)."""
    return invite_hash(key, secret), hashlib.sha256(key.strip().encode()).hexdigest()


def _aware(at: datetime) -> datetime:
    return at if at.tzinfo else at.replace(tzinfo=UTC)  # SQLite gives naive datetimes back


def invite_state(row: DemoInvite, now: datetime | None = None) -> str:
    if row.revoked_at is not None:
        return "revoked"
    return "expired" if _aware(row.expires_at) <= (now or datetime.now(UTC)) else "active"


def _row(row: DemoInvite) -> dict:
    return json_safe({"id": row.id, "name": row.name, "organization": row.organization, "email": row.email,
                      "prefix": row.prefix, "state": invite_state(row), "expires_at": row.expires_at,
                      "created_by": row.created_by, "created_at": row.created_at, "last_used_at": row.last_used_at,
                      "uses": row.uses})


def register_demo_invite_routes(app: FastAPI) -> None:
    @app.get("/v1/admin/demo-invites")
    def list_invites(request: Request, user: User = Depends(require_role("admin"))):
        with request.app.state.sessions() as db:
            rows = db.scalars(select(DemoInvite).where(DemoInvite.tenant_id == user.tenant_id)
                              .order_by(DemoInvite.id.desc())).all()
            settings = request.app.state.settings
            return {"invites": [_row(r) for r in rows], "demo_tenant": settings.demo_tenant or None,
                    "managed_by_control": pulls(settings)}

    @app.post("/v1/admin/demo-invites", status_code=201)
    def create_invite(body: InviteIn, request: Request, user: User = Depends(require_role("admin"))):
        """The key is in this answer only; send it to the person after the meeting."""
        settings = request.app.state.settings
        refuse_if_managed(settings)
        if not settings.demo_tenant:
            raise ApiError(409, "no_demo", "Set RCM_DEMO_TENANT to the synthetic tenant the demo opens")
        key = PREFIX + secrets.token_urlsafe(18)
        days = body.days or settings.demo_invite_days
        with request.app.state.sessions() as db:
            row = DemoInvite(tenant_id=user.tenant_id, name=body.name.strip(), organization=body.organization.strip(),
                             email=body.email.strip(), prefix=key[:12], key_hash=invite_hash(key, secret_value(settings.hash_secret)),
                             expires_at=datetime.now(UTC) + timedelta(days=days), created_by=user.user_id)
            db.add(row)
            db.flush()
            db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="demo_key_created",
                            object_type="demo_invite", object_id=str(row.id)))
            db.commit()
            return {**_row(row), "key": key}

    @app.delete("/v1/admin/demo-invites/{invite_id}", status_code=204)
    def revoke_invite(invite_id: int, request: Request, user: User = Depends(require_role("admin"))):
        refuse_if_managed(request.app.state.settings)
        with request.app.state.sessions() as db:
            row = db.get(DemoInvite, invite_id)
            if row is None or row.tenant_id != user.tenant_id:
                raise ApiError(404, "not_found", "Demo key not found")
            if row.revoked_at is None:
                row.revoked_at = datetime.now(UTC)
                db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="demo_key_revoked",
                                object_type="demo_invite", object_id=str(invite_id)))
                db.commit()
