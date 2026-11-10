"""Who is calling, in the shared kernel: people (JWT), hospital systems (API keys), roles, tenant scoping and the
platform owner. Every service, Control and the kernel's own routes authorize through here."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from rcm.config.settings import API_PROFILES, KEY_PREFIXES, LEGACY_KEY_PREFIX, PROFILE_SERVICES, secret_value
from rcm.db.models import ApiKey, UserAccount
from rcm.platform.errors import ApiError
from rcm.platform.hashing import hash_identifier

# a branch admin works in the services like an operator, and manages the people of their own branches only
# (rcm.admin.managers); the organization's administration stays the admin's
ROLES = {"viewer": 1, "operator": 2, "branch_admin": 2, "admin": 3}
MANAGERS = ("admin", "branch_admin")
ALGORITHM = "HS256"
KEY_CACHE_SECONDS = 60.0
# what an API key may call: scoring a request, checking a claim, looking up SBS codes, and who it is
MACHINE_PATHS = re.compile(r"^/v1/(score|claims/check|codes/(sbs|icd)(/.*)?|codes/search|dictation/process"
                           r"|dictation/encounters/[A-Za-z0-9-]+(/approve-and-predict)?|me)$")
_key_cache: dict[str, tuple[float, User | None]] = {}  # key HMAC -> (when read, principal or None)


@dataclass(frozen=True)
class User:
    user_id: str
    tenant_id: str
    role: str
    console: str = "app"  # "admin" when the person signed in through the admin console
    name: str | None = None  # the name shown in the app
    support: int | None = None  # a Teriaq support session (rcm.admin.support): its id
    key_id: int | None = None
    site_id: int | None = None
    key_services: tuple[str, ...] | None = None
    provider_id: str | None = None
    session_stamp: str | None = None


def create_token(secret: str, user_id: str, tenant_id: str, role: str, minutes: int = 60, console: str = "app",
                 name: str | None = None, support: int | None = None, session_stamp: str | None = None) -> str:
    claims = {"sub": user_id, "tenant_id": tenant_id, "role": role, "console": console,
              "exp": datetime.now(UTC) + timedelta(minutes=minutes)}
    if name:
        claims["name"] = name
    if support is not None:
        claims["support"] = support
    if session_stamp:
        claims["session_stamp"] = session_stamp
    return jwt.encode(claims, secret, algorithm=ALGORITHM)


def password_print(row: UserAccount) -> str:
    """A short print of the account's password hash: a session made before a password change no longer matches."""
    return hashlib.sha256(row.password_hash.encode()).hexdigest()[:16]


def decode_token(secret: str, token: str) -> User:
    try:
        claims = jwt.decode(token, secret, algorithms=[ALGORITHM])
        if claims.get("purpose"):  # a sign-in step's ticket (rcm.api.mfa_routes) is never a session
            raise KeyError("purpose")
        role = claims["role"]
        if role not in ROLES:
            raise KeyError(role)
        console = "admin" if claims.get("console") == "admin" and role in MANAGERS else "app"
        support = claims.get("support")
        return User(claims["sub"], claims["tenant_id"], role, console, claims.get("name"),
                    int(support) if support is not None else None, session_stamp=claims.get("session_stamp"))
    except (jwt.PyJWTError, KeyError) as exc:
        raise ApiError(401, "unauthorized", "Invalid or expired token") from exc


def current_user(request: Request, authorization: str | None = Header(default=None),
                 x_api_key: str | None = Header(default=None)) -> User:
    """A person's JWT (Authorization: Bearer), or a hospital system's key (X-API-Key) on the machine endpoints; then
    the subscription check (the route's service must be one the tenant has now and this person was given), and the
    hospital's network ranges (rcm.admin.network), or for a Teriaq support session its scope (rcm.admin.support)."""
    from rcm.admin import network, support
    from rcm.subscriptions.access import enforce

    if authorization and authorization.lower().startswith("bearer "):
        user = decode_token(secret_value(request.app.state.settings.jwt_secret), authorization.split(" ", 1)[1])
    elif x_api_key:
        if request.app.state.settings.product_profile == "control":
            raise ApiError(401, "unauthorized", "Use an operator sign-in session")
        settings = request.app.state.settings
        user = authenticate(request.app.state.sessions, secret_value(settings.hash_secret), x_api_key, request.url.path,
                            services=None if settings.product_profile == "suite"
                            else PROFILE_SERVICES[settings.product_profile])
        from rcm.platform.metering.service import limit_key

        if user.key_id is not None:  # every key call, metered or not
            limit_key(request.app.state.sessions, settings, user.tenant_id, user.key_id)
    else:
        raise ApiError(401, "unauthorized", "Missing bearer token or API key")
    if user.support is None and user.key_id is None and not user.user_id.startswith("demo:"):
        with request.app.state.sessions() as db:
            account = db.scalar(select(UserAccount).where(UserAccount.username == user.user_id))
            if account is not None and (not account.active or account.tenant_id != user.tenant_id
                                        or account.role != user.role
                                        or (user.session_stamp and user.session_stamp != password_print(account))):
                raise ApiError(401, "session_ended", "This account or its permissions changed; sign in again")
            if (request.app.state.settings.product_profile == "control" or request.app.state.settings.env == "prod") and account is None:
                raise ApiError(401, "session_ended", "Operator account not found")
            if request.app.state.settings.env == "prod" and not user.session_stamp:
                raise ApiError(401, "session_ended", "Renew the session to apply current account security")
            request.state.account = account
    if user.support is not None:
        support.check(request, user)
    else:
        network.check(request, user)
    _operator_only(request, user)
    enforce(request, user)
    path = request.url.path
    if request.method in {"POST", "PUT", "PATCH"} and path.startswith(("/v1/score", "/v1/claims", "/v1/recovery/", "/v1/dictation/", "/v1/batches")):
        from rcm.platform.privacy.policy import require_processing

        require_processing(request.app.state.sessions, request.app.state.settings, user.tenant_id)
    if request.method == "DELETE" and path.startswith("/v1/claims/"):
        from rcm.platform.privacy.models import DataPolicy

        with request.app.state.sessions() as db:
            policy = db.get(DataPolicy, user.tenant_id)
            if policy and (policy.legal_hold or (policy.preserve_until and policy.preserve_until >= datetime.now(UTC).date())):
                raise ApiError(409, "privacy_retention_hold", "The organization's retention hold prevents deletion")
    return user


def _operator_only(request: Request, user: User) -> None:
    """On the three API services hospital systems call by key (issued in Control); people sign in there only from
    Teriaq's own organization, or through a support session it opened."""
    settings = request.app.state.settings
    if (settings.product_profile in API_PROFILES and user.key_id is None and user.support is None
            and user.tenant_id != settings.platform_tenant):
        raise ApiError(403, "operator_only", "This service is called with an API key; people use operator accounts")


def key_hash(key: str, secret: str) -> str:
    return hash_identifier(key, f"{secret}:api-key")


def key_service(key: str) -> str | None:
    """The service a Control key names by its prefix (tq_pa_, tq_cl_, tq_doc_); None for any other key."""
    return next((service for service, prefix in KEY_PREFIXES.items() if key.startswith(prefix)), None)


def authenticate(sessions: sessionmaker[Session], secret: str, key: str, path: str, *,
                 services: frozenset[str] | None = None) -> User:
    """The principal a key stands for; 401 for an unknown or revoked key, 403 outside the machine endpoints.

    A Control key names its service: on a deployment of another service it is refused (403 `api_key_service`) before
    any lookup, and it is compared by its SHA-256. A `tq_live_` key (an organization admin's, before Control) is
    compared by the deployment's HMAC until the cut-over. `services` is the deployment's (None on the suite)."""
    key = key.strip()
    named = key_service(key)
    if named is not None and services is not None and named not in services:
        raise ApiError(403, "api_key_service", "This key belongs to another Teriaq service")
    if not MACHINE_PATHS.match(path):
        raise ApiError(403, "api_key_scope", "API keys can call the scoring and claim-check endpoints only")
    from rcm.platform.metering.service import utc
    from rcm.subscriptions.access import services_for

    if named is not None:
        digest = hashlib.sha256(key.encode()).hexdigest()
    elif key.startswith(LEGACY_KEY_PREFIX):
        digest = key_hash(key, secret)
    else:
        raise ApiError(401, "unauthorized", "Invalid, expired or revoked API key")
    with sessions() as db:
        row = db.scalar(select(ApiKey).where(ApiKey.key_hash == digest))
        now = datetime.now(UTC)
        if row is None or row.revoked_at is not None or (row.expires_at and utc(row.expires_at) <= now):
            raise ApiError(401, "unauthorized", "Invalid, expired or revoked API key")
        if named is not None and row.services != [named]:  # a Control key is one service's, by its row too
            raise ApiError(401, "unauthorized", "Invalid, expired or revoked API key")
        required = services_for("POST" if path in {"/v1/score", "/v1/claims/check"} else "GET", path)
        if required and row.services is not None and not required.intersection(row.services):
            raise ApiError(403, "api_key_scope", "This key is not licensed for the requested service")
        user = User(f"key:{row.prefix}", row.tenant_id, row.role, key_id=row.id, site_id=row.site_id,
                    key_services=tuple(row.services) if row.services is not None else None, provider_id=row.provider_id)
        # A live indexed lookup makes revocation/expiry effective across all workers immediately. Throttle this
        # cosmetic timestamp so high-volume clients do not require a separate write on every authentication.
        if row.last_used_at is None or (now - utc(row.last_used_at)).total_seconds() >= 60:
            row.last_used_at = now
            db.commit()
        return user


def clear_key_cache() -> None:
    _key_cache.clear()


def require_manager(user: User = Depends(current_user)) -> User:
    """An organization admin or a branch admin (what a branch admin may touch is checked by rcm.admin.managers)."""
    if user.role not in MANAGERS:
        raise ApiError(403, "forbidden", "Requires an administrator")
    return user


def require_role(role: str):
    def dependency(user: User = Depends(current_user)) -> User:
        if ROLES[user.role] < ROLES[role]:
            raise ApiError(403, "forbidden", f"Requires role {role}")
        return user

    return dependency


def require_owner(request: Request, user: User = Depends(require_role("admin"))) -> User:
    """Teriaq's owner console: an admin of RCM_PLATFORM_TENANT signed in through the admin console."""
    platform = request.app.state.settings.platform_tenant
    if not platform or user.tenant_id != platform or user.console != "admin":
        raise ApiError(403, "not_owner", "Only Teriaq's owner console can do this")
    return user
