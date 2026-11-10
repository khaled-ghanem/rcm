"""Signing in with the hospital's own accounts (rcm.admin.sso; docs/SECURITY.md, "Hospital sign-in (SSO)").

| Method & path | Who | Notes |
|---|---|---|
| GET /v1/admin/sso | admin | the connection (never its secret) and the redirect address to register at the provider |
| PUT /v1/admin/sso; DELETE /v1/admin/sso | admin | set it (the provider must answer its configuration) / remove it; not in a support session |
| PUT /v1/owner/tenants/{id}/sso | owner | {active?, enforce?}: switch it off or stop enforcing it (a provider outage) |
| POST /v1/auth/sso/start | anyone | {email, console}: the provider's sign-in address for that e-mail's hospital |
| GET /v1/auth/sso/callback | the provider | checks everything, then back to the app with a session (or with an error code) |

The session goes back to the app in the address's fragment (`/sso#t=...`, never sent to a server; the app removes it
at once), the same way a support session opens its tab.
"""

from __future__ import annotations

import hmac
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import quote, urlsplit

from fastapi import Depends, FastAPI, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select

from rcm.admin import invites, network, sso
from rcm.api import grants
from rcm.api.mfa_routes import finish_sign_in
from rcm.config.settings import secret_value
from rcm.db.models import AuditLog, Invitation, SsoConnection, SsoLogin, UserAccount
from rcm.logging import get_logger
from rcm.platform.accounts import AccountError, create_account
from rcm.platform.errors import ApiError, RateLimiter
from rcm.platform.identity import User, require_owner, require_role
from rcm.subscriptions.access import SeatsFull, check_people

log = get_logger(__name__)
COOKIE = "tq_sso"
COOKIE_PATH = "/v1/auth/sso"


class SsoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["entra", "google", "oidc"]
    directory: str | None = Field(default=None, max_length=64)  # Entra's directory (tenant) id
    issuer: str | None = Field(default=None, max_length=300)  # another provider's issuer address
    client_id: str = Field(min_length=3, max_length=300)
    client_secret: str | None = Field(default=None, max_length=500)  # empty: keep the stored one
    domains: list[str] = Field(min_length=1, max_length=10)
    join: Literal["invited", "domain"] = "invited"
    default_role: Literal["viewer", "operator"] = "viewer"
    enforce: bool = False
    active: bool = True


class OwnerSsoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    active: bool | None = None
    enforce: bool | None = None


class StartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=200)
    console: Literal["app", "admin"] = "app"


def connection(db, tenant_id: str) -> SsoConnection | None:
    return db.scalar(select(SsoConnection).where(SsoConnection.tenant_id == tenant_id))


def enforced(db, tenant_id: str) -> bool:
    row = connection(db, tenant_id)
    return bool(row and row.active and row.enforce)


def app_root(request: Request) -> str:
    """Where the platform lives (RCM_APP_URL, e.g. https://host/app), else this server's own address."""
    configured = request.app.state.settings.app_url
    return (configured or str(request.base_url)).rstrip("/")


def redirect_uri(request: Request) -> str:
    """The callback the hospital registers at its provider: this API under the platform's own origin."""
    configured = request.app.state.settings.app_url
    if configured:
        parts = urlsplit(configured)
        return f"{parts.scheme}://{parts.netloc}/v1/auth/sso/callback"
    return f"{str(request.base_url).rstrip('/')}/v1/auth/sso/callback"


def _username(db, email: str) -> str:
    """A free user name from the e-mail's local part (names are unique across hospitals)."""
    base = re.sub(r"[^a-z0-9._-]", ".", email.split("@")[0].lower()).strip("._-")[:56] or "user"
    base = base if len(base) >= 3 else f"{base}.sso"
    name, n = base, 1
    while db.scalar(select(UserAccount.id).where(UserAccount.username == name)) is not None:
        n += 1
        name = f"{base}-{n}"
    return name


def _person_account(db, conn: SsoConnection, person: sso.Person) -> UserAccount | None:
    """The hospital's account for this e-mail; else its pending invitation becomes one; else, when the hospital lets
    anyone of its domains in, a new account with the role it chose; else none."""
    row = db.scalar(select(UserAccount).where(UserAccount.tenant_id == conn.tenant_id,
                                              func.lower(UserAccount.email) == person.email)
                    .order_by(UserAccount.active.desc(), UserAccount.id))
    if row is not None:
        return row
    password = secrets.token_urlsafe(32)  # never told to anyone: the account signs in through the provider
    pending = [i for i in db.scalars(select(Invitation).where(Invitation.tenant_id == conn.tenant_id,
                                                              func.lower(Invitation.email) == person.email)).all()
               if invites.state(i) == "pending"]
    if pending:
        return invites.accept(db, pending[0], username=_username(db, person.email), password=password,
                              display_name=person.name)
    if conn.join == "domain":
        made = create_account(db, tenant_id=conn.tenant_id, username=_username(db, person.email), password=password,
                              role=conn.default_role, created_by="sso", display_name=person.name, email=person.email)
        db.add(AuditLog(tenant_id=conn.tenant_id, user_id=made.username, action="account_created",
                        object_type="account", object_id=str(made.id), detail={"via": "sso"}))
        return made
    return None


def register_sso_routes(app: FastAPI) -> None:
    starts = RateLimiter(30, 300.0)  # sign-in starts per address in five minutes

    # ---- the hospital's administration ------------------------------------------------------------------------

    @app.get("/v1/admin/sso")
    def get_sso(request: Request, user: User = Depends(require_role("admin"))):
        with request.app.state.sessions() as db:
            return {"connection": sso.payload(connection(db, user.tenant_id)), "redirect_uri": redirect_uri(request)}

    @app.put("/v1/admin/sso")
    def put_sso(body: SsoIn, request: Request, user: User = Depends(require_role("admin"))):
        settings = request.app.state.settings
        try:
            issuer = sso.issuer_for(body.provider, body.issuer, body.directory)
            domains = sso.clean_domains(body.domains)
            sso.discover(issuer, request.app.state.sso_http)  # the provider must answer before it is saved
        except sso.SsoError as exc:
            raise ApiError(422, exc.code, str(exc)) from exc
        with request.app.state.sessions() as db:
            taken = [c for c in db.scalars(select(SsoConnection).where(SsoConnection.tenant_id != user.tenant_id)).all()
                     if set(c.domains or []) & set(domains)]
            if taken:
                raise ApiError(409, "sso_domain_taken", "One of these domains already signs in to another organization")
            row = connection(db, user.tenant_id)
            if row is None and not body.client_secret:
                raise ApiError(422, "invalid_sso", "the client secret is needed the first time")
            if row is None:
                row = SsoConnection(tenant_id=user.tenant_id, updated_by=user.user_id, client_secret="")
                db.add(row)
            row.provider, row.issuer, row.client_id = body.provider, issuer, body.client_id.strip()
            row.directory = body.directory.strip().lower() if body.provider == "entra" and body.directory else None
            if body.client_secret:
                row.client_secret = sso.seal(body.client_secret.strip(), secret_value(settings.hash_secret))
            row.domains, row.join, row.default_role = domains, body.join, body.default_role
            row.enforce, row.active = body.enforce, body.active
            row.updated_by, row.updated_at = user.user_id, datetime.now(UTC)
            db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="sso_set", object_type="sso",
                            object_id=body.provider, detail={"enforce": body.enforce, "active": body.active}))
            db.commit()
            return {"connection": sso.payload(row), "redirect_uri": redirect_uri(request)}

    @app.delete("/v1/admin/sso", status_code=204)
    def delete_sso(request: Request, user: User = Depends(require_role("admin"))):
        with request.app.state.sessions() as db:
            row = connection(db, user.tenant_id)
            if row is not None:
                db.delete(row)
                db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="sso_removed", object_type="sso",
                                object_id=row.provider))
                db.commit()
        return Response(status_code=204)

    @app.put("/v1/owner/tenants/{tenant_id}/sso")
    def owner_sso(tenant_id: str, body: OwnerSsoIn, request: Request, user: User = Depends(require_owner)):
        with request.app.state.sessions() as db:
            row = connection(db, tenant_id)
            if row is None:
                raise ApiError(404, "not_found", "This hospital has no sign-in of its own")
            if body.active is not None:
                row.active = body.active
            if body.enforce is not None:
                row.enforce = body.enforce
            db.add(AuditLog(tenant_id=tenant_id, user_id=f"teriaq:{user.user_id}", action="sso_set", object_type="sso",
                            object_id=row.provider, detail={"enforce": row.enforce, "active": row.active}))
            db.commit()
            return {"connection": sso.payload(row)}

    # ---- signing in ----------------------------------------------------------------------------------------------

    @app.post("/v1/auth/sso/start")
    def start(body: StartIn, request: Request, response: Response):
        address = request.client.host if request.client else "unknown"
        starts.check(address)
        email = body.email.strip().lower()
        domain = email.rsplit("@", 1)[-1] if "@" in email else ""
        with request.app.state.sessions() as db:
            conn = next((c for c in db.scalars(select(SsoConnection).where(SsoConnection.active.is_(True))).all()
                         if domain in (c.domains or [])), None)
            if conn is None:
                raise ApiError(404, "sso_none", "No organization signs in with this e-mail's domain")
            try:
                found = sso.discover(conn.issuer, request.app.state.sso_http)
            except sso.SsoError as exc:
                raise ApiError(502, exc.code, str(exc)) from exc
            state, nonce, verifier = sso.new_login()
            db.execute(delete(SsoLogin).where(SsoLogin.created_at < datetime.now(UTC) - timedelta(days=1)))
            db.add(SsoLogin(state_hash=sso.state_key(state), tenant_id=conn.tenant_id, nonce=nonce, verifier=verifier,
                            console=body.console))
            db.commit()
            url = sso.authorize_url(found, conn.client_id, redirect_uri(request), state, nonce, verifier, conn.provider,
                                    conn.domains or [], email)
        response.set_cookie(COOKIE, state, max_age=sso.STATE_MINUTES * 60, path=COOKIE_PATH, httponly=True,
                            secure=request.url.scheme == "https" or request.app.state.settings.env == "prod",
                            samesite="lax")
        return {"url": url, "provider": conn.provider}

    @app.get("/v1/auth/sso/callback")
    def callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None):
        root = app_root(request)

        def back(reason: str) -> RedirectResponse:
            res = RedirectResponse(f"{root}/login?sso={quote(reason)}", status_code=303)
            res.delete_cookie(COOKIE, path=COOKIE_PATH)
            return res

        if error:
            return back("sso_cancelled" if error == "access_denied" else "sso_failed")
        cookie = request.cookies.get(COOKIE) or ""
        if not code or not state or not cookie or not hmac.compare_digest(cookie, state):
            return back("sso_state")  # not started in this browser (or the cookie expired)
        settings = request.app.state.settings
        now = datetime.now(UTC)
        with request.app.state.sessions() as db:
            login = db.get(SsoLogin, sso.state_key(state))
            if login is None or login.used_at is not None:
                return back("sso_state")
            created = login.created_at if login.created_at.tzinfo else login.created_at.replace(tzinfo=UTC)
            if now - created > timedelta(minutes=sso.STATE_MINUTES):
                return back("sso_state")
            login.used_at = now  # used once, whatever happens next
            db.commit()
            conn = connection(db, login.tenant_id)
            if conn is None or not conn.active:
                return back("sso_off")
            try:
                found = sso.discover(conn.issuer, request.app.state.sso_http)
                id_token = sso.exchange(found, request.app.state.sso_http, code=code, verifier=login.verifier,
                                        redirect_uri=redirect_uri(request), client_id=conn.client_id,
                                        client_secret=sso.unseal(conn.client_secret, secret_value(settings.hash_secret)))
                person = sso.validate(id_token, found, request.app.state.sso_http, client_id=conn.client_id,
                                      nonce=login.nonce, provider=conn.provider, directory=conn.directory,
                                      domains=conn.domains or [])
            except sso.SsoError as exc:
                log.warning("sso sign-in refused: %s (tenant %s)", exc.code, conn.tenant_id)
                db.add(AuditLog(tenant_id=conn.tenant_id, user_id="sso", action="sso_refused", object_type="sso",
                                object_id=exc.code, ip=request.client.host if request.client else None))
                db.commit()
                return back(exc.code)
            try:
                known = db.scalar(select(func.count(UserAccount.id)).where(UserAccount.tenant_id == conn.tenant_id))
                row = _person_account(db, conn, person)
                db.flush()
                if db.scalar(select(func.count(UserAccount.id)).where(UserAccount.tenant_id == conn.tenant_id)) != known:
                    check_people(db, conn.tenant_id)  # a new account: the subscriptions' seats must allow it
            except (AccountError, SeatsFull) as exc:
                db.rollback()
                return back("seats_full" if isinstance(exc, SeatsFull) else "sso_no_account")
            if row is None:
                db.rollback()
                return back("sso_no_account")
            if not row.active:
                db.rollback()
                return back("sso_inactive")
            try:
                network.check(request, User(row.username, row.tenant_id, row.role))
            except ApiError as exc:
                db.rollback()
                return back(str(exc.detail.get("code", "network_blocked")) if isinstance(exc.detail, dict) else "network_blocked")
            console = "admin" if login.console == "admin" and row.role == "admin" else "app"
            conn.last_used_at = now
            session = finish_sign_in(db, request, row, console, "sso")
        res = RedirectResponse(f"{root}/sso#t={session['access_token']}&e={session['expires_in']}"
                               f"&r={session['role']}&c={console}", status_code=303)
        res.delete_cookie(COOKIE, path=COOKIE_PATH)
        return grants.attach(request, res)  # the refresh cookie: staying signed in, as after a password
