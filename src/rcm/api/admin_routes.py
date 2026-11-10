"""A hospital's administration (docs/ARCHITECTURE.md, "Owner console and organization admin"): branches and network ranges, settings, invitations, support sessions,
the audit log and history uploads for its own model. Also the public side of invitations.

| Method & path | Who | Notes |
|---|---|---|
| GET /v1/admin/settings | admin | network mode, support access, the caller's address |
| PUT /v1/admin/settings/network | admin | {mode off\\|monitor\\|enforce}; 409 `network_lockout` if it would refuse the caller |
| PUT /v1/admin/settings/support | admin | {allowed, until?}: Teriaq support sessions allowed (until a date) |
| GET/POST /v1/admin/sites, PUT /v1/admin/sites/{id} | admin | branches: name, city, time zone, ranges, active |
| GET/POST /v1/admin/invitations, DELETE /{id} | admin | invite a person (role, services, branches); the token once |
| GET /v1/admin/support-sessions, POST /{id}/end | admin | Teriaq's sessions in this hospital; end one now |
| GET /v1/admin/audit?action=&before=&limit= | admin | the hospital's audit log, newest first |
| GET /v1/admin/model, POST /v1/admin/model/history, DELETE /v1/admin/model/runs/{id} | admin | own model, history uploads |
| GET/POST /v1/auth/invitations/{token} | anyone | what the invitation is; accept it (user name + password) -> signed in |
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Depends, FastAPI, File, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from rcm.admin import branches, invites, managers, mfa, network, support, training
from rcm.api.accounts import AccountError, account_payload
from rcm.api.security import ApiError, RateLimiter, User, create_token, require_manager, require_role
from rcm.config.settings import secret_value
from rcm.db.models import AuditLog, Invitation, Site, SupportSession, Tenant, TrainingRun, UserAccount
from rcm.jsonutil import json_safe
from rcm.logging import get_logger
from rcm.models.registry import Registry
from rcm.models.tenant_models import status as model_status
from rcm.subscriptions.access import SERVICES, clear_cache

log = get_logger("admin")
Service = Literal["recovery", "prior_auth", "claims", "documentation", "insights"]
Role = Literal["viewer", "operator", "branch_admin", "admin"]


class NetworkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["off", "monitor", "enforce"]


class SupportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    allowed: bool
    until: date | None = None


class SiteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    city: str = Field(default="", max_length=120)
    timezone: str = Field(default="Asia/Riyadh", max_length=64)
    ip_ranges: list[str] = Field(default_factory=list, max_length=50)


class SitePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=120)
    city: str | None = Field(default=None, max_length=120)
    timezone: str | None = Field(default=None, max_length=64)
    ip_ranges: list[str] | None = Field(default=None, max_length=50)
    active: bool | None = None


class InvitationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=200)
    display_name: str = Field(default="", max_length=100)
    role: Role = "operator"
    services: list[Service] | None = None
    sites: list[int] | None = None
    service_roles: dict[str, str] | None = None  # the role in each service (docs/ARCHITECTURE.md)
    days: int = Field(default=invites.DAYS, ge=1, le=30)


class AcceptIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=1, max_length=256)
    display_name: str | None = Field(default=None, max_length=100)


# ---- shared with the owner console (owner_routes) ---------------------------------------------------------------

def site_payload(row: Site) -> dict:
    return {"id": row.id, "name": row.name, "city": row.city, "timezone": row.timezone, "ip_ranges": row.ip_ranges or [],
            "active": row.active, "created_at": row.created_at}


def settings_payload(tenant: Tenant, db=None, mfa_on: bool = True) -> dict:
    """The hospital's security settings; with a database session also how many people use two-step sign-in (and how
    many who must have not set it up yet; `mfa_on` is the server's switch)."""
    support_cfg = (tenant.config_json or {}).get("support") or {}
    out: dict[str, dict] = {"network": {"mode": network.mode_of(tenant.config_json)},
           "support": {"allowed": bool(support_cfg.get("allowed")), "until": support_cfg.get("until"),
                       "open_now": support.allowed_now(tenant.config_json)},
           "mfa": {"policy": mfa.policy_of(tenant.config_json)}}
    if db is not None:
        people = db.scalars(select(UserAccount).where(UserAccount.tenant_id == tenant.id,
                                                      UserAccount.active.is_(True))).all()
        out["mfa"].update({"people": len(people), "enabled": sum(1 for p in people if mfa.enabled(p)),
                           "missing": sum(1 for p in people if not mfa.enabled(p)
                                          and mfa.required(p, tenant.config_json, mfa_on))})
    return out


def _config(tenant: Tenant, key: str, value: dict) -> None:
    config = dict(tenant.config_json or {})
    config[key] = value
    tenant.config_json = config  # a new dict: SQLAlchemy sees the change


def _zone(name: str) -> str:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ApiError(422, "invalid_site", f"{name!r} is not a time zone (e.g. Asia/Riyadh)") from exc
    return name


def _ranges(values: list[str]) -> list[str]:
    try:
        return network.normalise(values)
    except network.RangeError as exc:
        raise ApiError(422, "invalid_site", str(exc)) from exc


def create_site(db: Session, tenant_id: str, body: SiteIn, by: str) -> Site:
    row = Site(tenant_id=tenant_id, name=body.name.strip(), city=body.city.strip(), timezone=_zone(body.timezone),
               ip_ranges=_ranges(body.ip_ranges), created_by=by)
    db.add(row)
    db.flush()
    db.add(AuditLog(tenant_id=tenant_id, user_id=by, action="site_created", object_type="site", object_id=str(row.id),
                    detail={"ranges": len(row.ip_ranges)}))
    return row


def update_site(db: Session, row: Site, body: SitePatch, by: str, guard: tuple[str, str | None] | None) -> Site:
    """`guard` = (the admin's user name, address): refuse a change that would lock them out (None for the owner)."""
    ranges = _ranges(body.ip_ranges) if body.ip_ranges is not None else None
    if guard is not None and (ranges is not None or body.active is False):
        new = [] if body.active is False else (ranges if ranges is not None else row.ip_ranges)
        tenant = db.get(Tenant, row.tenant_id)
        mode = network.mode_of(tenant.config_json if tenant else None)
        if network.would_lock_out(db, row.tenant_id, guard[0], guard[1], mode, {row.id: new or []}):
            raise ApiError(409, "network_lockout", "This change would refuse your own address; add it to a branch first",
                           [{"address": guard[1]}])
    if body.name is not None:
        row.name = body.name.strip()
    if body.city is not None:
        row.city = body.city.strip()
    if body.timezone is not None:
        row.timezone = _zone(body.timezone)
    if ranges is not None:
        row.ip_ranges = ranges
    if body.active is not None:
        row.active = body.active
    db.add(AuditLog(tenant_id=row.tenant_id, user_id=by, action="site_changed", object_type="site",
                    object_id=str(row.id), detail={"ranges": len(row.ip_ranges or []), "active": row.active}))
    return row


def set_network(db: Session, tenant: Tenant, mode: str, by: str, guard: tuple[str, str | None] | None) -> dict:
    if guard is not None and network.would_lock_out(db, tenant.id, guard[0], guard[1], mode):
        raise ApiError(409, "network_lockout", "Enforcing now would refuse your own address; add it to a branch first",
                       [{"address": guard[1]}])
    _config(tenant, "network", {"mode": mode})
    db.add(AuditLog(tenant_id=tenant.id, user_id=by, action="network_mode", object_type="network", object_id=tenant.id,
                    detail={"mode": mode}))
    return settings_payload(tenant)


def audit_rows(db: Session, tenant_id: str, action: str | None, before: int | None, limit: int,
               users: list[str] | None = None) -> list[dict]:
    """The organization's log, newest first (`users`: only what these people did; a branch admin's view)."""
    query = select(AuditLog).where(AuditLog.tenant_id == tenant_id)
    if users is not None:
        query = query.where(AuditLog.user_id.in_(users))
    if action:
        query = query.where(AuditLog.action == action)
    if before:
        query = query.where(AuditLog.id < before)
    rows = db.scalars(query.order_by(AuditLog.id.desc()).limit(max(1, min(200, limit)))).all()
    return [{"id": r.id, "at": r.created_at, "user": r.user_id, "action": r.action, "object_type": r.object_type,
             "object_id": r.object_id, "ip": r.ip, "detail": r.detail} for r in rows]


def session_payload(row: SupportSession) -> dict:
    return {"id": row.id, "opened_by": row.opened_by, "reason": row.reason, "started_at": row.started_at,
            "ends_at": row.ends_at, "ended_at": row.ended_at, "ended_by": row.ended_by, "active": support.active(row)}


def invitation_link(settings, token: str) -> str | None:
    base = (settings.app_url or "").rstrip("/")
    return f"{base}/invite/{token}" if base else None


def send_invitation(settings, row: Invitation, hospital: str, link: str | None) -> bool:
    """E-mail the link when a mail sender is set up (SES); otherwise the inviter passes it on."""
    if not link or not settings.mail_from:
        return False
    try:
        from rcm.subscriptions.notify import mailer_for

        mailer_for(settings).send([row.email], f"Teriaq | ترياق: {hospital}",
                                  f"You are invited to {hospital} on Teriaq. Open this link to choose your user name "
                                  f"and password (it works once, until {row.expires_at:%Y-%m-%d}):\n{link}\n\n"
                                  f"أنت مدعو إلى {hospital} على منصة ترياق. افتح الرابط لاختيار اسم المستخدم وكلمة المرور:\n{link}")
        return True
    except Exception as exc:  # the invitation stands; the link is shown to pass on by hand
        log.error("invitation mail failed: %s", type(exc).__name__)
        return False


def make_invitation(db: Session, settings, tenant_id: str, body: InvitationIn, by: str) -> dict:
    try:
        row, token = invites.create(db, tenant_id=tenant_id, email=body.email, role=body.role, created_by=by,
                                    secret=secret_value(settings.hash_secret), display_name=body.display_name,
                                    services=list(body.services) if body.services is not None else None,
                                    sites=body.sites, days=body.days, service_roles=body.service_roles)
    except AccountError as exc:
        raise ApiError(422, "invalid_account", str(exc)) from exc
    tenant = db.get(Tenant, tenant_id)
    link = invitation_link(settings, token)
    mailed = send_invitation(settings, row, tenant.name if tenant else tenant_id, link)
    return {"invitation": json_safe(invites.payload(row)), "token": token, "link": link, "mailed": mailed}


def run_rows(db: Session, tenant_id: str) -> list[dict]:
    runs = db.scalars(select(TrainingRun).where(TrainingRun.tenant_id == tenant_id)
                      .order_by(TrainingRun.id.desc()).limit(20)).all()
    return [json_safe(training.run_payload(r)) for r in runs]


def model_view(request: Request, db: Session, tenant_id: str) -> dict:
    service = request.app.state.service
    registry = service.registry if service is not None else Registry(request.app.state.settings.registry_dir)
    try:
        now = model_status(registry, tenant_id)
        own = {"own": now["own"], "version": (now["production"] or {}).get("full"),
               "previous": bool(now["previous"]), "report": training.report_summary(now["report"])}
    except Exception:  # the registry may be unreadable for a moment: show the uploads anyway
        own = {"own": False, "version": None, "previous": False, "report": None}
    return {**own, "runs": run_rows(db, tenant_id)}


async def upload_history(request: Request, tenant_id: str, file: UploadFile, by: str) -> dict:
    from rcm.platform.privacy.policy import require_processing

    require_processing(request.app.state.sessions, request.app.state.settings, tenant_id, training=True)
    content = await file.read(training.MAX_BYTES + 1)
    with request.app.state.sessions() as db:
        try:
            run = training.save_upload(db, request.app.state.settings.data_dir, tenant_id, file.filename or "", content, by)
        except training.UploadError as exc:
            raise ApiError(422, "invalid_upload", str(exc)) from exc
        db.commit()
        return json_safe(training.run_payload(run))


def _ip(request: Request) -> str | None:
    return network.client_ip(request)


def register_admin_routes(app: FastAPI) -> None:
    accepts = RateLimiter(20, 300.0)  # invitation tokens are long, but guessing stays slow anyway

    def tenant_of(db: Session, user: User) -> Tenant:
        tenant = db.get(Tenant, user.tenant_id)
        if tenant is None:
            tenant = Tenant(id=user.tenant_id, name=user.tenant_id)
            db.add(tenant)
            db.flush()
        return tenant

    def guard(user: User, request: Request) -> tuple[str, str | None] | None:
        return None if user.support else (user.user_id, _ip(request))

    @app.get("/v1/admin/settings")
    def get_settings(request: Request, user: User = Depends(require_manager)):
        with request.app.state.sessions() as db:
            return {**settings_payload(tenant_of(db, user), db, request.app.state.settings.mfa_required),
                    "address": _ip(request)}

    @app.put("/v1/admin/settings/network")
    def put_network(body: NetworkIn, request: Request, user: User = Depends(require_role("admin"))):
        with request.app.state.sessions() as db:
            out = set_network(db, tenant_of(db, user), body.mode, user.user_id, guard(user, request))
            db.commit()
        network.clear_cache()
        return {**out, "address": _ip(request)}

    @app.put("/v1/admin/settings/support")
    def put_support(body: SupportIn, request: Request, user: User = Depends(require_role("admin"))):
        with request.app.state.sessions() as db:
            tenant = tenant_of(db, user)
            _config(tenant, "support", {"allowed": body.allowed, "until": body.until.isoformat() if body.until else None,
                                        "set_by": user.user_id})
            if not body.allowed:  # stopping access ends any session now
                for row in db.scalars(select(SupportSession).where(SupportSession.tenant_id == tenant.id,
                                                                   SupportSession.ended_at.is_(None))).all():
                    support.end_session(db, row, user.user_id)
            db.add(AuditLog(tenant_id=tenant.id, user_id=user.user_id, action="support_access", object_type="settings",
                            object_id=tenant.id, detail={"allowed": body.allowed,
                                                         "until": body.until.isoformat() if body.until else None}))
            db.commit()
            return settings_payload(tenant)

    @app.get("/v1/me/sites")
    def my_sites(request: Request, user: User = Depends(require_role("viewer"))):
        """The branches whose data this person sees (rcm.admin.branches): to switch between them, and to say which
        one an upload is for. `all`: the whole hospital's data is theirs too."""
        with request.app.state.sessions() as db:
            scope = branches.reach(db, user, SERVICES)  # within the branches the subscriptions cover
            rows = db.scalars(select(Site).where(Site.tenant_id == user.tenant_id, Site.active.is_(True))
                              .order_by(Site.name)).all()
            # all: every branch's data is theirs; whole: an upload may also go to the whole organization (no branch)
            return {"all": scope is None or branches.UNASSIGNED in scope, "whole": scope is None,
                    "sites": [{"id": r.id, "name": r.name, "city": r.city} for r in rows if scope is None or r.id in scope]}

    @app.get("/v1/admin/sites")
    def list_sites(request: Request, user: User = Depends(require_manager)):
        with request.app.state.sessions() as db:
            where = managers.scope(db, user)  # a branch admin: their own branches
            rows = [r for r in db.scalars(select(Site).where(Site.tenant_id == user.tenant_id).order_by(Site.name)).all()
                    if where is None or r.id in where]
            return {"sites": [json_safe(site_payload(r)) for r in rows], "address": _ip(request)}

    @app.post("/v1/admin/sites", status_code=201)
    def add_site(body: SiteIn, request: Request, user: User = Depends(require_role("admin"))):
        with request.app.state.sessions() as db:
            row = create_site(db, user.tenant_id, body, user.user_id)
            db.commit()
            network.clear_cache()
            return json_safe(site_payload(row))

    @app.put("/v1/admin/sites/{site_id}")
    def change_site(site_id: int, body: SitePatch, request: Request, user: User = Depends(require_manager)):
        with request.app.state.sessions() as db:
            where = managers.scope(db, user)
            row = db.get(Site, site_id)
            if row is None or row.tenant_id != user.tenant_id or (where is not None and row.id not in where):
                raise ApiError(404, "not_found", "Branch not found")
            if where is not None and body.active is not None:
                raise ApiError(403, "branch_scope", "Only the organization's admin opens or closes a branch")
            update_site(db, row, body, user.user_id, guard(user, request))
            db.commit()
            network.clear_cache()
            return json_safe(site_payload(row))

    @app.get("/v1/admin/invitations")
    def list_invitations(request: Request, user: User = Depends(require_manager)):
        with request.app.state.sessions() as db:
            where = managers.scope(db, user)
            rows = [r for r in db.scalars(select(Invitation).where(Invitation.tenant_id == user.tenant_id)
                                          .order_by(Invitation.id.desc()).limit(100)).all()
                    if where is None or (r.sites and set(r.sites) <= where)]
            return {"invitations": [json_safe(invites.payload(r)) for r in rows]}

    @app.post("/v1/admin/invitations", status_code=201)
    def invite(body: InvitationIn, request: Request, user: User = Depends(require_manager)):
        with request.app.state.sessions() as db:
            managers.check_grant(managers.scope(db, user), body.role, body.sites)
            out = make_invitation(db, request.app.state.settings, user.tenant_id, body, user.user_id)
            db.commit()
            return out

    @app.delete("/v1/admin/invitations/{invitation_id}", status_code=204)
    def revoke_invitation(invitation_id: int, request: Request, user: User = Depends(require_manager)):
        with request.app.state.sessions() as db:
            where = managers.scope(db, user)
            row = db.get(Invitation, invitation_id)
            if row is None or row.tenant_id != user.tenant_id or (where is not None and not (row.sites and set(row.sites) <= where)):
                raise ApiError(404, "not_found", "Invitation not found")
            if row.revoked_at is None and row.accepted_at is None:
                row.revoked_at = datetime.now(UTC)
                db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="invitation_revoked",
                                object_type="invitation", object_id=str(row.id)))
                db.commit()

    @app.get("/v1/admin/support-sessions")
    def list_support(request: Request, user: User = Depends(require_role("admin"))):
        with request.app.state.sessions() as db:
            rows = db.scalars(select(SupportSession).where(SupportSession.tenant_id == user.tenant_id)
                              .order_by(SupportSession.id.desc()).limit(50)).all()
            return {"sessions": [json_safe(session_payload(r)) for r in rows]}

    @app.post("/v1/admin/support-sessions/{session_id}/end")
    def end_support(session_id: int, request: Request, user: User = Depends(require_role("admin"))):
        with request.app.state.sessions() as db:
            row = db.get(SupportSession, session_id)
            if row is None or row.tenant_id != user.tenant_id:
                raise ApiError(404, "not_found", "Support session not found")
            support.end_session(db, row, user.user_id)
            db.commit()
            return json_safe(session_payload(row))

    @app.get("/v1/admin/audit")
    def audit(request: Request, action: str | None = None, before: int | None = None, limit: int = 50,
              user: User = Depends(require_manager)):
        with request.app.state.sessions() as db:
            where = managers.scope(db, user)
            people = None
            if where is not None:  # a branch admin: what their people (and they) did
                people = [r.username for r in db.scalars(select(UserAccount).where(UserAccount.tenant_id == user.tenant_id))
                          if managers.manages(where, r)] + [user.user_id]
            return {"events": json_safe(audit_rows(db, user.tenant_id, action, before, limit, people))}

    @app.get("/v1/admin/model")
    def get_model(request: Request, user: User = Depends(require_role("admin"))):
        with request.app.state.sessions() as db:
            return json_safe(model_view(request, db, user.tenant_id))

    @app.post("/v1/admin/model/history", status_code=201)
    async def post_history(request: Request, file: UploadFile = File(...), user: User = Depends(require_role("admin"))):
        if user.support:
            raise ApiError(403, "support_scope", "History files are uploaded by the hospital or from the owner console")
        return await upload_history(request, user.tenant_id, file, user.user_id)

    @app.delete("/v1/admin/model/runs/{run_id}", status_code=204)
    def discard_run(run_id: int, request: Request, user: User = Depends(require_role("admin"))):
        if user.support:  # the hospital's own data: only the hospital or the owner console deletes it
            raise ApiError(403, "support_scope", "History files are deleted by the hospital or from the owner console")
        with request.app.state.sessions() as db:
            run = db.get(TrainingRun, run_id)
            if run is None or run.tenant_id != user.tenant_id or run.status != "uploaded":
                raise ApiError(404, "not_found", "No history waiting with that number")
            training.discard(db, run, user.user_id)
            db.commit()

    # ---- the public side of invitations --------------------------------------------------------------------------

    @app.get("/v1/auth/invitations/{token}")
    def see_invitation(token: str, request: Request):
        accepts.check(_ip(request) or "unknown")
        with request.app.state.sessions() as db:
            row = invites.find(db, token, secret_value(request.app.state.settings.hash_secret))
            if row is None:
                raise ApiError(404, "invalid_invitation", "This invitation link is not valid")
            return json_safe(invites.preview(db, row))

    @app.post("/v1/auth/invitations/{token}")
    def accept_invitation(token: str, body: AcceptIn, request: Request):
        accepts.check(_ip(request) or "unknown")
        settings = request.app.state.settings
        with request.app.state.sessions() as db:
            row = invites.find(db, token, secret_value(settings.hash_secret))
            if row is None:
                raise ApiError(404, "invalid_invitation", "This invitation link is not valid")
            try:
                account = invites.accept(db, row, username=body.username, password=body.password,
                                         display_name=body.display_name)
            except AccountError as exc:
                code = "invitation_used" if invites.state(row) != "pending" else "invalid_account"
                raise ApiError(409 if code == "invitation_used" else 422, code, str(exc)) from exc
            db.commit()
            clear_cache()
            minutes = settings.session_minutes
            console = "app"
            return {"access_token": create_token(secret_value(settings.jwt_secret), account.username, account.tenant_id, account.role,
                                                 minutes=minutes, console=console, name=account.display_name),
                    "token_type": "bearer", "expires_in": minutes * 60, "role": account.role, "console": console,
                    "account": json_safe(account_payload(account))}
