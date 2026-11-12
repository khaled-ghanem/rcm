"""Signing in to the web app, the demo, and the admin's list of people.

| Method & path | Who | Notes |
|---|---|---|
| GET /v1/auth/options | anyone | whether demo keys are accepted |
| POST /v1/auth/login | anyone | {username, password, console: app|admin}; the admin console accepts admins only; with two-step sign-in on (or required) it answers {mfa: verify or enroll, mfa_token} instead of a session (rcm.api.mfa_routes) |
| POST /v1/auth/demo | anyone | {key}: a demo key from the admin (demo_invites.py) -> a session in the synthetic demo tenant |
| POST /v1/auth/refresh | the browser's refresh cookie | a new session without the password (rcm.api.grants); 401 `session_ended` |
| POST /v1/auth/logout | the browser's refresh cookie | ends it (204); trusted browsers stay trusted |
| DELETE /v1/me/sessions | a person | signs every browser of this account out (their refresh grants end) |
| GET /v1/admin/users, POST /v1/admin/users, PUT /v1/admin/users/{id} | admin | the tenant's accounts |

A wrong name and a wrong password get the same answer. Failed attempts are limited per name and per address, so
guessing is slow while signing in again and again never locks anyone out. The token says which door was used (`console`): the web app shows the admin console only to a session that came
through the admin sign-in, even for an admin who signed in through the ordinary one.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from rcm.admin import managers, mfa, network
from rcm.api import demo_spaces, grants
from rcm.api.demo_spaces import invite_hashes, invite_state
from rcm.api.mfa_routes import challenge, finish_sign_in, issue_session
from rcm.config.settings import secret_value
from rcm.db.models import AuditLog, DemoInvite, Site, SsoConnection, Tenant, UserAccount
from rcm.jsonutil import json_safe
from rcm.platform.accounts import (
    AccountError,
    account_payload,
    active_admins,
    check_email,
    check_password,
    create_account,
    find_and_verify,
    hash_password,
    normalize_username,
)
from rcm.platform.errors import ApiError, RateLimiter
from rcm.platform.identity import MANAGERS, User, current_user, password_print, require_manager, require_role
from rcm.platform.workspaces.service import protect_owner, protect_owner_credentials
from rcm.subscriptions import roles as service_roles
from rcm.subscriptions.access import SeatsFull, check_assignable, check_people, clear_cache, tenant_access


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)
    console: Literal["app", "admin"] = "app"


class DemoKeyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=8, max_length=100)
    # "sample": the shared synthetic demo; "own": the key's private trial space for its own test files (demo_trials)
    space: Literal["sample", "own"] = "sample"


Service = Literal["recovery", "prior_auth", "claims", "documentation", "insights"]


class AccountIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=3, max_length=64)
    display_name: str | None = Field(default=None, max_length=100)
    role: Literal["viewer", "operator", "branch_admin", "admin"] = "operator"
    password: str = Field(min_length=1, max_length=256)
    email: str | None = Field(default=None, max_length=200)
    services: list[Service] | None = None  # None = every service of the hospital


class AccountPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str | None = Field(default=None, max_length=100)
    role: Literal["viewer", "operator", "branch_admin", "admin"] | None = None
    active: bool | None = None
    password: str | None = Field(default=None, max_length=256)
    email: str | None = Field(default=None, max_length=200)  # "" clears it
    services: list[Service] | None = None
    all_services: bool | None = None  # true: the person may use every service again (clears `services`)
    sites: list[int] | None = None  # the branches this person works at (their network ranges apply)
    all_sites: bool | None = None  # true: every branch again (clears `sites`)
    service_roles: dict[str, str] | None = None  # the role in each service (docs/ARCHITECTURE.md, "Access model"); replaces the map


def sso_enforced(db, tenant_id: str) -> bool:
    """The hospital signs its staff in through its own provider only (rcm.admin.sso)."""
    row = db.scalar(select(SsoConnection).where(SsoConnection.tenant_id == tenant_id))
    return bool(row and row.active and row.enforce)


def _ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _unique(services: Sequence[str] | None) -> list[str] | None:
    return None if services is None else list(dict.fromkeys(services))


def _assignable(db, tenant_id: str, services: Sequence[str] | None) -> None:
    try:
        check_assignable(db, tenant_id, None if services is None else list(services))
    except ValueError as exc:
        raise AccountError(f"{exc} is not one of your organization's services") from exc


def _branches(db, tenant_id: str, sites: list[int]) -> list[int]:
    known = set(db.scalars(select(Site.id).where(Site.tenant_id == tenant_id, Site.active.is_(True))).all())
    if any(s not in known for s in sites):
        raise AccountError("one of those branches is not this hospital's")
    return list(dict.fromkeys(sites))


def _seats(db, tenant_id: str) -> None:
    db.flush()
    try:
        check_people(db, tenant_id)
    except SeatsFull as exc:
        raise ApiError(409, "seats_full", f"The {exc.service} subscription allows {exc.seats} people",
                       [{"service": exc.service, "seats": exc.seats}]) from exc


def register_auth_routes(app: FastAPI) -> None:
    # only failed attempts count: eight wrong passwords per name and forty per address in five minutes (a hospital's
    # staff often share one address, and signing in many times must never lock anyone out)
    name_limiter = RateLimiter(8, 300.0)
    address_limiter = RateLimiter(40, 300.0)
    refresh_limiter = RateLimiter(60, 300.0)  # refresh cookies that open nothing, per address

    def ended(request: Request, message: str) -> JSONResponse:
        """401 for a refresh that opens nothing, clearing the browser's cookie so it stops asking."""
        grants.queue_cookie(request, grants.refresh_cookie(request), None)
        return grants.attach(request, JSONResponse(  # type: ignore[return-value]
            {"error": {"code": "session_ended", "message": message, "details": []}}, status_code=401))

    @app.get("/v1/auth/options")
    def options(request: Request):
        settings = request.app.state.settings
        return {"demo": settings.product_profile == "suite" and bool(settings.demo_tenant)}

    @app.post("/v1/auth/login")
    def login(body: LoginIn, request: Request, response: Response):
        name = normalize_username(body.username)
        address_limiter.refuse_if_full(_ip(request))
        name_limiter.refuse_if_full(name)
        with request.app.state.sessions() as db:
            row = find_and_verify(db, body.username, body.password)
            if row is None:
                address_limiter.add(_ip(request))
                name_limiter.add(name)
                raise ApiError(401, "invalid_credentials", "The user name or the password is not right")
            if body.console == "admin" and row.role not in MANAGERS:
                raise ApiError(403, "not_admin", "This account is not an administrator")
            if row.role != "admin" and sso_enforced(db, row.tenant_id):  # admins keep a way in when the provider is down
                raise ApiError(403, "sso_required", "Your organization signs in with its own accounts")
            network.check(request, User(row.username, row.tenant_id, row.role))  # its branches' ranges, if enforced
            second = challenge(db, request, row, body.console)  # two-step sign-in: the code (or setting it up) first
            if second is not None:
                return second
            # no code asked: none is used, or this browser is trusted for this person (rcm.api.grants)
            session = finish_sign_in(db, request, row, body.console, "trusted_browser" if mfa.enabled(row) else None)
            grants.attach(request, response)
            return session

    @app.post("/v1/auth/refresh")
    def refresh(request: Request, response: Response):
        """A new session for the person this browser's refresh cookie stands for, checked again as at sign-in
        (active, same password, the branch's network, the organization's sign-in rules); the cookie is renewed."""
        settings = request.app.state.settings
        refresh_limiter.refuse_if_full(_ip(request))
        with request.app.state.sessions() as db:
            found = grants.find(db, request, request.cookies.get(grants.refresh_cookie(request)), grants.REFRESH)
            if found is None:
                refresh_limiter.add(_ip(request))
                return ended(request, "Sign in again")
            grant, row, previous = found
            tenant = db.get(Tenant, row.tenant_id)
            config = (tenant.config_json or {}) if tenant is not None else {}
            if ((row.role != "admin" and grant.method != "sso" and sso_enforced(db, row.tenant_id))
                    or (mfa.required(row, config, settings.mfa_required) and not mfa.enabled(row))):
                grant.revoked_at = datetime.now(UTC)
                db.commit()
                return ended(request, "Your organization's sign-in rules changed: sign in again")
            network.check(request, User(row.username, row.tenant_id, row.role))
            console = grant.console if grant.console != "admin" or row.role in MANAGERS else "app"
            if not previous:  # the token another tab just replaced: the browser already holds the new one
                token = grants.rotate(db, request, grant, settings.refresh_days)
                grants.queue_cookie(request, grants.refresh_cookie(request), token, settings.refresh_days)
            db.commit()
            grants.attach(request, response)
            return issue_session(settings, row.username, row.tenant_id, row.role, console, row.display_name,
                                 session_stamp=password_print(row))

    @app.post("/v1/auth/logout", status_code=204)
    def logout(request: Request):
        with request.app.state.sessions() as db:
            grants.revoke_token(db, request, request.cookies.get(grants.refresh_cookie(request)), grants.REFRESH)
            db.commit()
        grants.queue_cookie(request, grants.refresh_cookie(request), None)
        return grants.attach(request, Response(status_code=204))

    @app.delete("/v1/me/sessions")
    def sign_out_everywhere(request: Request, response: Response, user: User = Depends(current_user)):
        """Every browser of this account must sign in again (sessions already open end within session_minutes)."""
        with request.app.state.sessions() as db:
            row = db.scalar(select(UserAccount).where(UserAccount.username == user.user_id))
            if row is None or row.tenant_id != user.tenant_id:
                raise ApiError(404, "no_account", "This sign-in has no account of its own")
            ended_count = grants.revoke_account(db, row.id, grants.REFRESH)
            db.add(AuditLog(tenant_id=row.tenant_id, user_id=row.username, action="signed_out_everywhere",
                            object_type="account", object_id=str(row.id), ip=_ip(request)))
            db.commit()
        grants.queue_cookie(request, grants.refresh_cookie(request), None)
        grants.attach(request, response)
        return {"ended": ended_count}

    @app.post("/v1/auth/demo")
    def demo(body: DemoKeyIn, request: Request, response: Response):
        settings = request.app.state.settings
        if not settings.demo_tenant:
            raise ApiError(404, "no_demo", "No demo is offered on this server")
        address_limiter.refuse_if_full(_ip(request))
        now = datetime.now(UTC)
        with request.app.state.sessions() as db:
            row = db.scalar(select(DemoInvite).where(
                DemoInvite.key_hash.in_(invite_hashes(body.key, secret_value(settings.hash_secret)))))
            state = invite_state(row, now) if row is not None else "unknown"
            if row is None or state != "active":
                address_limiter.add(_ip(request))
                if state == "expired":
                    raise ApiError(401, "demo_key_expired", "This demo key has expired")
                raise ApiError(401, "invalid_demo_key", "This demo key is not valid")
            row.last_used_at, row.uses = now, row.uses + 1
            tenant = demo_spaces.ensure_trial(db, row) if body.space == "own" else settings.demo_tenant
            db.add(AuditLog(tenant_id=row.tenant_id, user_id=f"demo:{row.prefix}", action="signed_in_demo",
                            object_type="demo_invite", object_id=str(row.id), ip=_ip(request),
                            detail={"space": body.space}))
            # a demo session is never renewed: a refresh cookie left by someone's earlier sign-in goes
            grants.revoke_token(db, request, request.cookies.get(grants.refresh_cookie(request)), grants.REFRESH)
            db.commit()
            grants.queue_cookie(request, grants.refresh_cookie(request), None)
            grants.attach(request, response)
            expires = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=UTC)
            left = max(1, int((expires - now) / timedelta(minutes=1)))
            return issue_session(settings, f"demo:{row.prefix}", tenant, "operator", "app", row.name,
                                 minutes=min(settings.session_minutes, left))

    @app.get("/v1/admin/users")
    def list_users(request: Request, user: User = Depends(require_manager)):
        """The organization's people (a branch admin: the staff of their branches, and themselves)."""
        with request.app.state.sessions() as db:
            where = managers.scope(db, user)
            rows = [r for r in db.scalars(select(UserAccount).where(UserAccount.tenant_id == user.tenant_id)
                                          .order_by(UserAccount.role.desc(), UserAccount.username)).all()
                    if managers.manages(where, r) or r.username == user.user_id]
            # the services the hospital can give people, with how many active people may use each and the seats
            services = [{"service": s, "state": a.state, "seats": a.seats,
                         "used": sum(1 for r in rows if r.active and (r.services is None or s in r.services))}
                        for s, a in tenant_access(db, user.tenant_id).items() if a.usable]
            return {"users": [json_safe(account_payload(r)) for r in rows], "services": services,
                    "roles": {s: list(service_roles.LEVELS[s]) for s in service_roles.LEVELS},
                    "templates": service_roles.TEMPLATES}

    @app.post("/v1/admin/users", status_code=201)
    def create_user(body: AccountIn, request: Request, user: User = Depends(require_role("admin"))):
        with request.app.state.sessions() as db:
            try:
                _assignable(db, user.tenant_id, body.services)
                row = create_account(db, tenant_id=user.tenant_id, username=body.username, password=body.password,
                                     role=body.role, created_by=user.user_id, display_name=body.display_name,
                                     email=body.email, services=_unique(body.services))
            except AccountError as exc:
                raise ApiError(422, "invalid_account", str(exc)) from exc
            _seats(db, user.tenant_id)
            db.commit()
            return json_safe(account_payload(row))

    @app.put("/v1/admin/users/{account_id}")
    def update_user(account_id: int, body: AccountPatch, request: Request, user: User = Depends(require_manager)):
        with request.app.state.sessions() as db:
            where = managers.scope(db, user)
            row = db.get(UserAccount, account_id)
            if row is None or row.tenant_id != user.tenant_id or not managers.manages(where, row):
                raise ApiError(404, "not_found", "Account not found")
            if where is not None:  # a branch admin: staff roles within their branches only
                managers.check_grant(where, body.role or row.role,
                                     None if body.all_sites else (body.sites if body.sites is not None else row.sites))
            loses_admin = row.role == "admin" and row.active and (
                (body.role is not None and body.role != "admin") or body.active is False)
            protect_owner(db, row, body.role, body.active)
            if body.password is not None or body.email is not None:
                protect_owner_credentials(db, row, user.user_id)
            if loses_admin and active_admins(db, user.tenant_id) <= 1:
                raise ApiError(409, "last_admin", "The hospital needs at least one active administrator")
            if body.display_name is not None and body.display_name.strip():
                row.display_name = body.display_name.strip()[:100]
            if body.role is not None:
                row.role = body.role
            if body.active is not None:
                row.active = body.active
            if body.password:
                try:
                    check_password(body.password)
                except AccountError as exc:
                    raise ApiError(422, "invalid_account", str(exc)) from exc
                row.password_hash, row.password_changed_at = hash_password(body.password), datetime.now(UTC)
            try:
                if body.service_roles is not None:
                    offered = [s for s, a in tenant_access(db, user.tenant_id).items() if a.usable]
                    row.service_roles = service_roles.clean(body.service_roles, offered)
                    if row.role == "viewer":  # service roles decide now: the account is staff
                        row.role = "operator"
                if body.email is not None:
                    row.email = check_email(body.email)
                if body.all_services:
                    row.services = None
                elif body.services is not None:
                    _assignable(db, user.tenant_id, body.services)
                    row.services = _unique(body.services)
                if body.all_sites:
                    row.sites = None
                elif body.sites is not None:
                    row.sites = _branches(db, user.tenant_id, body.sites)
                if row.role == "branch_admin" and not row.sites:
                    raise AccountError("a branch admin needs the branches they manage")
            except service_roles.RoleError as exc:
                raise ApiError(422, "invalid_account", str(exc)) from exc
            except AccountError as exc:
                raise ApiError(422, "invalid_account", str(exc)) from exc
            db.flush()
            _seats(db, user.tenant_id)
            db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="account_changed",
                            object_type="account", object_id=str(row.id)))
            db.commit()
            clear_cache()  # this worker applies the new services at once; others within a minute
            network.clear_cache()
            return json_safe(account_payload(row))
