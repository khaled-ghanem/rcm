"""Two-step sign-in routes (rcm.admin.mfa; docs/SECURITY.md, "Two-step sign-in").

| Method & path | Who | Notes |
|---|---|---|
| POST /v1/auth/mfa | after the password | {mfa_token, code}: an app code or a recovery code -> the session |
| POST /v1/auth/mfa/setup, /v1/auth/mfa/activate | after the password, when required and not set up | QR + key; first code -> recovery codes + the session |
| GET /v1/me/mfa; POST /v1/me/mfa/setup, /activate, /recovery-codes, /disable | the person | their own two-step sign-in |
| PUT /v1/admin/settings/mfa | admin | {policy: admins\\|all}: who must use it in this hospital |
| POST /v1/admin/users/{id}/mfa/reset | admin | another person's (lost phone); never one's own, never in a support session |
| POST /v1/owner/tenants/{id}/users/{account_id}/mfa/reset | owner | a hospital's admin who lost theirs, after checking who asks |
| PUT /v1/owner/tenants/{id}/mfa | owner | {policy: admins\\|all\\|optional}; "optional" (nobody is made to) only Teriaq sets |
| DELETE /v1/me/trusted-browsers | the person | every browser trusted to skip the code asks again |

The code step also takes `remember`: the browser is trusted for `trusted_device_days` (rcm.api.grants) and the password
alone signs this person in there until then, a new password or a reset second step.

The password step answers a short ticket (`mfa_token`, five minutes, purpose "mfa") instead of a session when the
account has two-step sign-in or must set it up. The ticket is never accepted as a session, dies when the password
changes, and only completes the step it was made for. Wrong codes are limited per account.
"""

from __future__ import annotations

import hashlib
import time
from datetime import UTC, datetime, timedelta
from typing import Literal

import jwt
from fastapi import Depends, FastAPI, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from rcm.admin import managers, mfa
from rcm.admin.org_settings import settings_payload
from rcm.api import grants
from rcm.config.settings import secret_value
from rcm.db.models import AuditLog, Tenant, UserAccount
from rcm.jsonutil import json_safe
from rcm.platform.accounts import account_payload
from rcm.platform.errors import ApiError, RateLimiter
from rcm.platform.identity import (
    ALGORITHM,
    User,
    create_token,
    current_user,
    password_print,
    require_manager,
    require_owner,
    require_role,
)
from rcm.platform.workspaces.service import protect_owner_credentials

TICKET_MINUTES = 5


class CodeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=6, max_length=20)


class TicketIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mfa_token: str = Field(min_length=10, max_length=2000)


class TicketCodeIn(TicketIn):
    code: str = Field(min_length=6, max_length=20)
    remember: bool = False  # trust this browser: the code is not asked here again for a while


class PolicyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy: Literal["admins", "all"]


class OwnerPolicyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy: Literal["admins", "all", "optional"]


def _ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def issue_session(settings, user_id: str, tenant_id: str, role: str, console: str, name: str,
                  minutes: int | None = None, session_stamp: str | None = None) -> dict:
    minutes = minutes or settings.session_minutes
    token = create_token(secret_value(settings.jwt_secret), user_id, tenant_id, role, minutes=minutes, console=console, name=name,
                         session_stamp=session_stamp)
    return {"access_token": token, "token_type": "bearer", "expires_in": minutes * 60, "role": role, "console": console}


def finish_sign_in(db, request: Request, row: UserAccount, console: str, how: str | None = None,
                   remember: bool = False) -> dict:
    """The person is in: note the time and the door (and which second step was used), and answer the session. The
    browser also gets a refresh grant (staying signed in) in place of any it had, and, when the person passed the
    code step and asked for it, a trusted-browser grant (rcm.api.grants; the caller attaches the cookies)."""
    settings = request.app.state.settings
    row.last_login_at = datetime.now(UTC)
    db.add(AuditLog(tenant_id=row.tenant_id, user_id=row.username, action=f"signed_in_{console}",
                    object_type="account", object_id=str(row.id), ip=_ip(request),
                    detail={"mfa": how} if how else None))
    grants.revoke_token(db, request, request.cookies.get(grants.refresh_cookie(request)), grants.REFRESH)
    if settings.refresh_days > 0:
        token = grants.issue(db, request, row, grants.REFRESH, settings.refresh_days, console,
                             "sso" if how == "sso" else "password")
        grants.queue_cookie(request, grants.refresh_cookie(request), token, settings.refresh_days)
    if remember and how in ("otp", "recovery") and settings.trusted_device_days > 0 and mfa.enabled(row):
        token = grants.issue(db, request, row, grants.DEVICE, settings.trusted_device_days, console)
        grants.queue_cookie(request, grants.device_cookie(row.username, grants.cookie_prefix(request)), token, settings.trusted_device_days)
    db.commit()
    return issue_session(settings, row.username, row.tenant_id, row.role, console, row.display_name,
                         session_stamp=password_print(row))


def trusted_browser(db, request: Request, row: UserAccount) -> bool:
    """This browser holds a live trusted-browser grant for this account (the code step was passed here lately)."""
    found = grants.find(db, request, request.cookies.get(grants.device_cookie(row.username, grants.cookie_prefix(request))), grants.DEVICE)
    if found is None or found[1].id != row.id:  # another account's grant under this one's cookie name opens nothing
        return False
    found[0].last_used_at = datetime.now(UTC)
    return True


def _fingerprint(row: UserAccount) -> str:
    return hashlib.sha256(row.password_hash.encode()).hexdigest()[:16]


def _config(db, tenant_id: str) -> dict:
    tenant = db.get(Tenant, tenant_id)
    return (tenant.config_json or {}) if tenant is not None else {}


def challenge(db, request: Request, row: UserAccount, console: str) -> dict | None:
    """After a right password: a ticket for the second step (or for setting it up), or None when neither applies (a
    trusted browser counts as the second step: the caller signs the person in with how="trusted_browser")."""
    settings = request.app.state.settings
    if mfa.enabled(row):
        if trusted_browser(db, request, row):
            return None
        step = "verify"
    elif mfa.required(row, _config(db, row.tenant_id), settings.mfa_required):
        step = "enroll"
    else:
        return None
    ticket = jwt.encode({"sub": row.username, "tenant_id": row.tenant_id, "purpose": "mfa", "step": step,
                         "console": console, "pwd": _fingerprint(row),
                         "exp": datetime.now(UTC) + timedelta(minutes=TICKET_MINUTES)},
                        secret_value(settings.jwt_secret), algorithm=ALGORITHM)
    return {"mfa": step, "mfa_token": ticket, "expires_in": TICKET_MINUTES * 60, "console": console,
            "trust_days": settings.trusted_device_days}  # how long "trust this browser" lasts (0: not offered)


def _ticket(db, request: Request, token: str, step: str) -> tuple[UserAccount, str]:
    try:
        claims = jwt.decode(token, secret_value(request.app.state.settings.jwt_secret), algorithms=[ALGORITHM])
    except jwt.PyJWTError as exc:
        raise ApiError(401, "mfa_ticket", "Sign in again: the sign-in step has expired") from exc
    if claims.get("purpose") != "mfa" or claims.get("step") != step:
        raise ApiError(401, "mfa_ticket", "Sign in again: the sign-in step has expired")
    row = db.scalar(select(UserAccount).where(UserAccount.username == claims.get("sub")))
    if row is None or not row.active or row.tenant_id != claims.get("tenant_id") or claims.get("pwd") != _fingerprint(row):
        raise ApiError(401, "mfa_ticket", "Sign in again: the sign-in step has expired")
    return row, "admin" if claims.get("console") == "admin" and row.role == "admin" else "app"


def _setup_payload(request: Request, row: UserAccount) -> dict:
    settings = request.app.state.settings
    secret = mfa.begin_enrolment(row, secret_value(settings.hash_secret))
    uri = mfa.otpauth_uri(secret, row.username, settings.mfa_issuer)
    return {"secret": secret, "uri": uri, "qr": mfa.qr_image(uri)}


def _account(db, user: User) -> UserAccount:
    """The signed-in person's own account (a demo, a key or a support session has none)."""
    row = db.scalar(select(UserAccount).where(UserAccount.username == user.user_id))
    if row is None or row.tenant_id != user.tenant_id or not row.active:
        raise ApiError(404, "no_account", "This sign-in has no account of its own")
    return row


def register_mfa_routes(app: FastAPI) -> None:
    code_limiter = RateLimiter(5, 300.0)  # wrong codes per account in five minutes (a right one never counts)

    def wrong(db, row: UserAccount) -> ApiError:
        """A wrong code counts against the account; whatever else the request changed is kept."""
        db.commit()
        code_limiter.add(row.username)
        return ApiError(401, "invalid_code", "That code is not right")

    def audit(db, row: UserAccount, action: str, by: str | None = None, request: Request | None = None) -> None:
        db.add(AuditLog(tenant_id=row.tenant_id, user_id=by or row.username, action=action, object_type="account",
                        object_id=str(row.id), ip=_ip(request) if request else None))

    # ---- the second step of signing in -------------------------------------------------------------------------

    @app.post("/v1/auth/mfa")
    def verify(body: TicketCodeIn, request: Request, response: Response):
        settings = request.app.state.settings
        with request.app.state.sessions() as db:
            row, console = _ticket(db, request, body.mfa_token, "verify")
            code_limiter.refuse_if_full(row.username)
            how = mfa.verify(row, body.code, secret_value(settings.hash_secret), time.time())
            if how is None:
                raise wrong(db, row)
            if how == "recovery":
                audit(db, row, "mfa_recovery_used", request=request)
            left = mfa.recovery_left(row)
            session = finish_sign_in(db, request, row, console, how, remember=body.remember)
            grants.attach(request, response)
            return {**session, "mfa_used": how, "recovery_left": left}

    @app.post("/v1/auth/mfa/setup")
    def setup_at_sign_in(body: TicketIn, request: Request):
        with request.app.state.sessions() as db:
            row, _ = _ticket(db, request, body.mfa_token, "enroll")
            payload = _setup_payload(request, row)
            db.commit()
            return payload

    @app.post("/v1/auth/mfa/activate")
    def activate_at_sign_in(body: TicketCodeIn, request: Request, response: Response):
        settings = request.app.state.settings
        with request.app.state.sessions() as db:
            row, console = _ticket(db, request, body.mfa_token, "enroll")
            code_limiter.refuse_if_full(row.username)
            try:
                codes = mfa.finish_enrolment(row, body.code, secret_value(settings.hash_secret), time.time())
            except mfa.MfaError as exc:
                raise wrong(db, row) from exc
            audit(db, row, "mfa_enabled", request=request)
            session = finish_sign_in(db, request, row, console, "otp", remember=body.remember)
            grants.attach(request, response)
            return {"recovery_codes": codes, "session": session}

    # ---- the person's own ---------------------------------------------------------------------------------------

    def my_state(db, request: Request, row: UserAccount) -> dict:
        settings = request.app.state.settings
        return json_safe({**mfa.state(row, _config(db, row.tenant_id), settings.mfa_required),
                          "trusted_browsers": grants.live_count(db, row.id, grants.DEVICE),
                          "trusted_days": settings.trusted_device_days})

    @app.get("/v1/me/mfa")
    def my_mfa(request: Request, user: User = Depends(current_user)):
        with request.app.state.sessions() as db:
            return my_state(db, request, _account(db, user))

    @app.delete("/v1/me/trusted-browsers")
    def forget_browsers(request: Request, response: Response, user: User = Depends(current_user)):
        """Every browser trusted to skip the code asks for it again (this one's cookie goes too)."""
        with request.app.state.sessions() as db:
            row = _account(db, user)
            ended = grants.revoke_account(db, row.id, grants.DEVICE)
            audit(db, row, "trusted_browsers_forgotten", request=request)
            db.commit()
            grants.queue_cookie(request, grants.device_cookie(row.username, grants.cookie_prefix(request)), None)
            grants.attach(request, response)
            return {**my_state(db, request, row), "ended": ended}

    @app.post("/v1/me/mfa/setup")
    def my_setup(request: Request, user: User = Depends(current_user)):
        with request.app.state.sessions() as db:
            row = _account(db, user)
            if mfa.enabled(row):
                raise ApiError(409, "mfa_on", "Two-step sign-in is already on; turn it off first to move it to a new phone")
            payload = _setup_payload(request, row)
            db.commit()
            return payload

    @app.post("/v1/me/mfa/activate")
    def my_activate(body: CodeIn, request: Request, user: User = Depends(current_user)):
        settings = request.app.state.settings
        with request.app.state.sessions() as db:
            row = _account(db, user)
            code_limiter.refuse_if_full(row.username)
            try:
                codes = mfa.finish_enrolment(row, body.code, secret_value(settings.hash_secret), time.time())
            except mfa.MfaError as exc:
                raise wrong(db, row) from exc
            audit(db, row, "mfa_enabled", request=request)
            db.commit()
            return {"recovery_codes": codes}

    def _with_app_code(db, request: Request, user: User, code: str) -> UserAccount:
        """The account, once a code from the app (not a recovery code) proves the phone is at hand."""
        row = _account(db, user)
        if not mfa.enabled(row):
            raise ApiError(409, "mfa_off", "Two-step sign-in is not on")
        code_limiter.refuse_if_full(row.username)
        secret = mfa.unseal(row.mfa_secret or "", secret_value(request.app.state.settings.hash_secret))
        step = mfa.matching_step(secret, code, time.time(), row.mfa_last_step)
        if step is None:
            raise wrong(db, row)
        row.mfa_last_step = step
        return row

    @app.post("/v1/me/mfa/recovery-codes")
    def my_new_codes(body: CodeIn, request: Request, user: User = Depends(current_user)):
        with request.app.state.sessions() as db:
            row = _with_app_code(db, request, user, body.code)
            codes = mfa.new_recovery_codes(row, secret_value(request.app.state.settings.hash_secret))
            audit(db, row, "mfa_codes_renewed", request=request)
            db.commit()
            return {"recovery_codes": codes}

    @app.post("/v1/me/mfa/disable")
    def my_disable(body: CodeIn, request: Request, user: User = Depends(current_user)):
        settings = request.app.state.settings
        with request.app.state.sessions() as db:
            row = _account(db, user)
            if mfa.required(row, _config(db, row.tenant_id), settings.mfa_required):
                raise ApiError(409, "mfa_required", "Your organization requires two-step sign-in for your account")
            row = _with_app_code(db, request, user, body.code)
            mfa.reset(row)
            audit(db, row, "mfa_disabled", request=request)
            db.commit()
            return my_state(db, request, row)

    # ---- the hospital's administration ------------------------------------------------------------------------

    @app.put("/v1/admin/settings/mfa")
    def set_policy(body: PolicyIn, request: Request, user: User = Depends(require_role("admin"))):
        with request.app.state.sessions() as db:
            tenant = db.get(Tenant, user.tenant_id)
            if tenant is None:
                raise ApiError(404, "not_found", "Hospital not found")
            config = dict(tenant.config_json or {})
            config["security"] = {**(config.get("security") or {}), "mfa": body.policy}
            tenant.config_json = config
            db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="mfa_policy", object_type="tenant",
                            object_id=user.tenant_id, detail={"policy": body.policy}))
            db.commit()
            return settings_payload(tenant, db, request.app.state.settings.mfa_required)

    def reset_account(db, tenant_id: str, account_id: int, by: str, request: Request) -> dict:
        row = db.get(UserAccount, account_id)
        if row is None or row.tenant_id != tenant_id:
            raise ApiError(404, "not_found", "Account not found")
        mfa.reset(row)
        audit(db, row, "mfa_reset", by=by, request=request)
        db.commit()
        code_limiter.forget(row.username)
        return json_safe(account_payload(row))

    @app.post("/v1/admin/users/{account_id}/mfa/reset")
    def admin_reset(account_id: int, request: Request, user: User = Depends(require_manager)):
        with request.app.state.sessions() as db:
            row = db.get(UserAccount, account_id)
            if row is not None and row.username == user.user_id:
                raise ApiError(409, "mfa_self", "Turn your own two-step sign-in off from your account page")
            if row is not None and not managers.manages(managers.scope(db, user), row):
                raise ApiError(404, "not_found", "Account not found")  # a branch admin: only their own people
            if row is not None and row.tenant_id == user.tenant_id:
                protect_owner_credentials(db, row, user.user_id)
            return reset_account(db, user.tenant_id, account_id, user.user_id, request)

    @app.post("/v1/owner/tenants/{tenant_id}/users/{account_id}/mfa/reset")
    def owner_reset(tenant_id: str, account_id: int, request: Request, user: User = Depends(require_owner)):
        with request.app.state.sessions() as db:
            return reset_account(db, tenant_id, account_id, f"teriaq:{user.user_id}", request)

    @app.put("/v1/owner/tenants/{tenant_id}/mfa")
    def owner_policy(tenant_id: str, body: OwnerPolicyIn, request: Request, user: User = Depends(require_owner)):
        """Who must use two-step sign-in in an organization; "optional" (nobody is made to, its administrators
        included) is Teriaq's call only, for development and demonstration organizations."""
        with request.app.state.sessions() as db:
            tenant = db.get(Tenant, tenant_id)
            if tenant is None:
                raise ApiError(404, "not_found", "Hospital not found")
            config = dict(tenant.config_json or {})
            config["security"] = {**(config.get("security") or {}), "mfa": body.policy}
            tenant.config_json = config
            db.add(AuditLog(tenant_id=tenant_id, user_id=f"teriaq:{user.user_id}", action="mfa_policy",
                            object_type="tenant", object_id=tenant_id, detail={"policy": body.policy}))
            db.commit()
            return {"tenant_id": tenant_id, "policy": body.policy}
