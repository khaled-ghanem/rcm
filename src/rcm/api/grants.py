"""Staying signed in and trusted browsers (docs/SECURITY.md, "Sessions").

Two things a browser may hold between sign-ins, both random tokens in HttpOnly cookies scoped to `/v1/auth` (the page's
scripts never see them, and no other API call carries them), both kept in `auth_grants` only as HMACs:

- `refresh` (cookie `tq_refresh`): made at every sign-in. When the short session (`session_minutes`) ends, the web app
  asks `POST /v1/auth/refresh` for a new one instead of sending the person back to the sign-in page. Each use replaces
  the token (the one before stays good for `ROTATION_GRACE` seconds, for two tabs asking at once; after that, showing
  it again ends the grant: someone copied it). It lasts `refresh_days` after its last use; signing out ends it.
- `device` (cookie `tq_dev_<account>`): made when the person passed the second step and ticked "trust this browser".
  For `trusted_device_days` the password alone signs them in on that browser. One cookie per account, so a shared
  workstation keeps each person's own.

Both are tied to fingerprints of the password hash (and, for a device, of the authenticator secret): a new password,
a second step reset or set up again, or a deactivated account ends them, with no list to clean.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import Request, Response
from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session

from rcm.config.settings import secret_value
from rcm.data.privacy import hash_identifier
from rcm.db.models import AuthGrant, UserAccount

REFRESH, DEVICE = "refresh", "device"
REFRESH_COOKIE = "tq_refresh"
COOKIE_PATH = "/v1/auth"
ROTATION_GRACE = 60  # seconds the replaced refresh token still works (another tab's request already on its way)


def _aware(when: datetime) -> datetime:
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def password_print(row: UserAccount) -> str:
    return hashlib.sha256(row.password_hash.encode()).hexdigest()[:16]


def mfa_print(row: UserAccount) -> str | None:
    return hashlib.sha256(row.mfa_secret.encode()).hexdigest()[:16] if row.mfa_secret else None


def cookie_prefix(request: Request) -> str:
    profile = request.app.state.settings.product_profile
    return "tq" if profile == "suite" else "tq_" + profile


def refresh_cookie(request: Request) -> str:
    return cookie_prefix(request) + "_refresh"


def device_cookie(username: str, prefix: str = "tq") -> str:
    return prefix + "_dev_" + hashlib.sha256(username.encode()).hexdigest()[:12]


def _hash(token: str, secret: str) -> str:
    return hash_identifier(token, f"{secret}:auth-grant")


def issue(db: Session, request: Request, row: UserAccount, kind: str, days: int, console: str = "app",
          method: str = "password") -> str:
    """A new grant for this account (its token, shown only to the browser); the account's ended grants go."""
    now = datetime.now(UTC)
    db.execute(delete(AuthGrant).where(AuthGrant.account_id == row.id, or_(
        AuthGrant.expires_at < now - timedelta(days=1), AuthGrant.revoked_at.is_not(None))))
    token = secrets.token_urlsafe(32)
    db.add(AuthGrant(tenant_id=row.tenant_id, account_id=row.id, kind=kind,
                     token_hash=_hash(token, secret_value(request.app.state.settings.hash_secret)), console=console, method=method,
                     pwd=password_print(row), mfa=mfa_print(row) if kind == DEVICE else None,
                     user_agent=(request.headers.get("user-agent") or "")[:200], created_at=now, last_used_at=now,
                     expires_at=now + timedelta(days=days)))
    return token


def find(db: Session, request: Request, token: str | None, kind: str) -> tuple[AuthGrant, UserAccount, bool] | None:
    """The live grant this token stands for and its account (and whether the token was the one just replaced), or
    None. A replaced refresh token shown after the grace period ends the grant: it was copied."""
    if not token or len(token) > 200:
        return None
    digest = _hash(token, secret_value(request.app.state.settings.hash_secret))
    now = datetime.now(UTC)
    grant = db.scalar(select(AuthGrant).where(AuthGrant.token_hash == digest, AuthGrant.kind == kind))
    previous = False
    if grant is None and kind == REFRESH:
        grant = db.scalar(select(AuthGrant).where(AuthGrant.prev_hash == digest, AuthGrant.kind == kind))
        if grant is None:
            return None
        previous = True
        if grant.rotated_at is None or (now - _aware(grant.rotated_at)).total_seconds() > ROTATION_GRACE:
            grant.revoked_at = now
            db.commit()
            return None
    if grant is None or grant.revoked_at is not None or _aware(grant.expires_at) <= now:
        return None
    row = db.get(UserAccount, grant.account_id)
    if (row is None or not row.active or row.tenant_id != grant.tenant_id or grant.pwd != password_print(row)
            or (kind == DEVICE and (grant.mfa is None or grant.mfa != mfa_print(row)))):
        return None
    return grant, row, previous


def rotate(db: Session, request: Request, grant: AuthGrant, days: int) -> str:
    """A new token for a refresh grant (the old one works a little longer), its life counted again from now."""
    now = datetime.now(UTC)
    token = secrets.token_urlsafe(32)
    grant.prev_hash, grant.rotated_at = grant.token_hash, now
    grant.token_hash = _hash(token, secret_value(request.app.state.settings.hash_secret))
    grant.last_used_at, grant.expires_at = now, now + timedelta(days=days)
    return token


def revoke_token(db: Session, request: Request, token: str | None, kind: str) -> None:
    if token and len(token) <= 200:
        digest = _hash(token, secret_value(request.app.state.settings.hash_secret))
        db.execute(update(AuthGrant).where(AuthGrant.kind == kind, or_(AuthGrant.token_hash == digest,
                                                                       AuthGrant.prev_hash == digest))
                   .values(revoked_at=datetime.now(UTC)))


def revoke_account(db: Session, account_id: int, kind: str | None = None) -> int:
    """End an account's grants (one kind, or all): signing out everywhere, forgetting trusted browsers."""
    query = update(AuthGrant).where(AuthGrant.account_id == account_id, AuthGrant.revoked_at.is_(None))
    if kind:
        query = query.where(AuthGrant.kind == kind)
    return db.execute(query.values(revoked_at=datetime.now(UTC))).rowcount or 0  # type: ignore[attr-defined]


def live_count(db: Session, account_id: int, kind: str) -> int:
    now = datetime.now(UTC)
    rows = db.scalars(select(AuthGrant).where(AuthGrant.account_id == account_id, AuthGrant.kind == kind,
                                              AuthGrant.revoked_at.is_(None))).all()
    return sum(1 for g in rows if _aware(g.expires_at) > now)


# ---- cookies --------------------------------------------------------------------------------------------------------

def _secure(request: Request) -> bool:
    return request.url.scheme == "https" or request.app.state.settings.env == "prod"


def queue_cookie(request: Request, name: str, value: str | None, days: int = 0) -> None:
    """A cookie to set (or, with None, to clear) on the answer: the sign-in helpers do not hold the response."""
    if not hasattr(request.state, "cookies"):
        request.state.cookies = []
    request.state.cookies.append((name, value, days))


def attach(request: Request, response: Response) -> Response:
    """Write the cookies the sign-in steps queued onto the answer."""
    for name, value, days in getattr(request.state, "cookies", []):
        if value is None:
            response.delete_cookie(name, path=COOKIE_PATH, httponly=True, secure=_secure(request), samesite="lax")
        else:
            response.set_cookie(name, value, max_age=days * 86400, path=COOKIE_PATH, httponly=True,
                                secure=_secure(request), samesite="lax")
    request.state.cookies = []
    return response
