"""Demo keys issued by the owner in Control, and the signed snapshot the demo deployment pulls.

After the introductory meeting the owner gives a prospect a key that opens the synthetic demo. It used to be made on the
demo itself (src/rcm/api/demo_invites.py); now Control is the one console (MASTER_PLAN.md, phase 3b). Control keeps only
the key's SHA-256, the same rule as its API keys (rcm.control.entitlements): the key is `tq_demo_` plus 24 random bytes,
shown once, so the demo can check a key without sharing any secret with Control. Every change is a row of Control's audit
(the key never is); the newest of those rows is the snapshot's version. The demo pulls the list next to the entitlements
(rcm.control.pull) and enforces it locally; Control never calls the demo.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import Depends, FastAPI, Request
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from rcm.control.models import ControlDemoInvite, OperatorAudit
from rcm.control.schemas import DemoInviteIn, ReasonIn
from rcm.control.service import audit
from rcm.jsonutil import json_safe
from rcm.platform.errors import ApiError
from rcm.platform.identity import User, require_owner
from rcm.platform.metering.service import utc

PREFIX = "tq_demo_"
DEMO_ACTIONS = ("demo_key_issued", "demo_key_revoked")
DEFAULT_DAYS = 7


def new_demo_key() -> tuple[str, str, str]:
    """(key, its SHA-256 hex, the prefix shown in lists). The key itself is returned once and never stored."""
    key = PREFIX + secrets.token_urlsafe(24)  # 32 random URL-safe characters after the prefix
    return key, hashlib.sha256(key.encode()).hexdigest(), key[:12]


def demo_version(db) -> int:
    """The demo snapshot's version: the newest audit row of a demo key change (0 before the first)."""
    return int(db.scalar(select(func.max(OperatorAudit.id)).where(OperatorAudit.action.in_(DEMO_ACTIONS))) or 0)


def state(row: ControlDemoInvite, now: datetime | None = None) -> str:
    if row.revoked_at is not None:
        return "revoked"
    return "expired" if utc(row.expires_at) <= (now or datetime.now(UTC)) else "active"


def public(row: ControlDemoInvite) -> dict:
    # never the hash: the list shows the prefix a person can match against the key they handed over
    return json_safe({"id": row.id, "name": row.name, "organization": row.organization, "email": row.email,
                      "prefix": row.prefix, "state": state(row), "expires_at": row.expires_at,
                      "revoked_at": row.revoked_at, "revoked_reason": row.revoked_reason,
                      "created_by": row.created_by, "created_at": row.created_at})


def register_demo_key_routes(app: FastAPI) -> None:
    def sessions(request: Request):
        return request.app.state.sessions

    @app.get("/v1/control/demo-invites")
    def demo_invites(request: Request, user: User = Depends(require_owner)):
        with sessions(request)() as db:
            rows = db.scalars(select(ControlDemoInvite).order_by(ControlDemoInvite.created_at.desc())).all()
            return {"invites": [public(r) for r in rows]}

    @app.post("/v1/control/demo-invites", status_code=201)
    def issue_demo_invite(body: DemoInviteIn, request: Request, user: User = Depends(require_owner)):
        """The key is in this answer only; give it to the prospect after the meeting."""
        key, hashed, prefix = new_demo_key()
        expires = datetime.now(UTC) + timedelta(days=body.days or DEFAULT_DAYS)
        try:
            with sessions(request).begin() as db:
                row = ControlDemoInvite(name=body.name.strip(), organization=body.organization.strip(),
                                        email=body.email.strip(), prefix=prefix, sha256=hashed, expires_at=expires,
                                        created_by=user.user_id)
                db.add(row)
                db.flush()
                audit(db, user.user_id, "demo_key_issued", row.id, {"prefix": prefix, "expires_at": expires.isoformat()})
                return {**public(row), "key": key}
        except IntegrityError:  # a 192-bit collision is not going to happen; an error is better than a repeated key
            raise ApiError(409, "duplicate_demo_key", "Try again") from None

    @app.post("/v1/control/demo-invites/{invite_id}/revoke")
    def revoke_demo_invite(invite_id: UUID, body: ReasonIn, request: Request, user: User = Depends(require_owner)):
        with sessions(request).begin() as db:
            row = db.get(ControlDemoInvite, str(invite_id))
            if row is None:
                raise ApiError(404, "not_found", "Demo key not found")
            if row.revoked_at is None:
                row.revoked_at, row.revoked_reason = datetime.now(UTC), body.reason
                audit(db, user.user_id, "demo_key_revoked", row.id, {"prefix": row.prefix, "reason": body.reason})
            return public(row)
