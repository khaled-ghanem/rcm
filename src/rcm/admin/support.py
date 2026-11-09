"""Support sessions: Teriaq's owner acting in a hospital's admin console (docs/SECURITY.md).

Only while the hospital allows it (its admin turns support access on, optionally until a date), for a stated reason,
for 15 to 120 minutes. The session's token is an admin token of the hospital with a `support` claim; it reaches the
administration only (people, branches, settings, payers, rules, names, codes), never the services' patient-level
data, cannot make API keys, delete history or change who may open support sessions, and stops working the moment the
session ends (either side can end it). Every change it makes is written to the hospital's audit log.
"""

from __future__ import annotations

import re
import time
from datetime import UTC, date, datetime, timedelta

from fastapi import Request
from sqlalchemy.orm import Session, sessionmaker

from rcm.db.models import AuditLog, SupportSession, Tenant

MIN_MINUTES, MAX_MINUTES = 15, 120
CHECK_SECONDS = 15.0  # an ended session stops within this long on every worker
# the administration, not the data: what a support session may call at all
ALLOWED = re.compile(r"^/v1/(me|models|reference/options|review/names|mapping(/.*)?|codes/.*|admin/.*)$")
# within that, what it may not do even so: make credentials, delete data, or grant itself access
REFUSED = [("POST", re.compile(r"^/v1/admin/api-keys$")), ("DELETE", re.compile(r"^/v1/admin/member-history$")),
           ("PUT", re.compile(r"^/v1/admin/settings/(support|mfa)$")), ("PUT", re.compile(r"^/v1/admin/sso$")),
           ("DELETE", re.compile(r"^/v1/admin/sso$")), ("PUT", re.compile(r"^/v1/admin/subscription/")),
           ("PUT", re.compile(r"^/v1/admin/settings/recovery$")),
           ("POST", re.compile(r"^/v1/admin/users/\d+/mfa/reset$"))]  # nor two-step sign-in: the hospital's own


def _utc(moment: datetime | None) -> datetime | None:
    if moment is None:
        return None
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment


def allowed_now(config: dict | None, today: date | None = None) -> bool:
    """The hospital's admin allows support access (and the date they set has not passed)."""
    support = (config or {}).get("support") or {}
    if not support.get("allowed"):
        return False
    until = support.get("until")
    return not until or date.fromisoformat(until) >= (today or datetime.now(UTC).date())


def active(session: SupportSession | None, now: datetime | None = None) -> bool:
    now = now or datetime.now(UTC)
    return session is not None and session.ended_at is None and _utc(session.ends_at) > now  # type: ignore[operator]


def open_session(db: Session, tenant_id: str, opened_by: str, reason: str, minutes: int) -> SupportSession:
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise LookupError("no such hospital")
    if not allowed_now(tenant.config_json):
        raise PermissionError("the hospital does not allow support access now")
    minutes = max(MIN_MINUTES, min(MAX_MINUTES, int(minutes)))
    now = datetime.now(UTC)
    row = SupportSession(tenant_id=tenant_id, opened_by=opened_by, reason=reason.strip()[:300], started_at=now,
                         ends_at=now + timedelta(minutes=minutes))
    db.add(row)
    db.flush()
    _seen.pop(row.id, None)  # never an earlier verdict on this number (another database's, in tests)
    db.add(AuditLog(tenant_id=tenant_id, user_id=f"teriaq:{opened_by}", action="support_opened",
                    object_type="support_session", object_id=str(row.id),
                    detail={"reason": row.reason, "minutes": minutes}))
    return row


def end_session(db: Session, row: SupportSession, ended_by: str) -> None:
    if row.ended_at is None:
        row.ended_at, row.ended_by = datetime.now(UTC), ended_by
        db.add(AuditLog(tenant_id=row.tenant_id, user_id=ended_by, action="support_ended",
                        object_type="support_session", object_id=str(row.id)))
    _seen.pop(row.id, None)


_seen: dict[int, tuple[float, bool]] = {}


def check(request: Request, user) -> None:
    """A support token: its session must still be open, the path must be administration, and changes are audited."""
    from rcm.api.security import ApiError  # the security module imports this one

    path, method = request.url.path, request.method
    hit = _seen.get(user.support)
    if hit is None or time.monotonic() - hit[0] > CHECK_SECONDS:
        sessions: sessionmaker[Session] = request.app.state.sessions
        with sessions() as db:
            row = db.get(SupportSession, user.support)
            ok = active(row) and row is not None and row.tenant_id == user.tenant_id
        hit = (time.monotonic(), ok)
        _seen[user.support] = hit
    if not hit[1]:
        raise ApiError(401, "support_ended", "This support session has ended")
    if not ALLOWED.match(path) or any(m == method and p.match(path) for m, p in REFUSED):
        raise ApiError(403, "support_scope", "A support session reaches the administration only")
    if method not in ("GET", "HEAD", "OPTIONS"):
        with request.app.state.sessions() as db:
            db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="support_change",
                            object_type="request", object_id=path[:64], detail={"method": method},
                            ip=request.client.host if request.client else None))
            db.commit()
