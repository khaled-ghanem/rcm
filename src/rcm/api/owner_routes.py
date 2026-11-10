"""Teriaq's owner console: the hospitals, the services each one subscribes to and until when (docs/ARCHITECTURE.md, "Owner console and organization admin").

| Method & path | Notes |
|---|---|
| GET /v1/owner/tenants | every tenant: its services with state and dates, people, usage |
| POST /v1/owner/tenants | a new hospital with its first admin and its services (201; 409 `tenant_exists`) |
| PUT /v1/owner/tenants/{id}/services/{service} | add or change a service: dates, plan, seats, grace days, suspension |
| DELETE /v1/owner/tenants/{id}/services/{service} | remove a service (204) |
| POST /v1/owner/reminders/run | send the reminders that are due now (also run daily: python -m rcm.subscriptions.notify) |
| GET /v1/owner/tenants/{id} | one hospital: subscription, branches, settings, admins, invitations, support sessions, model |
| PUT /v1/owner/tenants/{id}/network | {mode}: the owner's break-glass (no lock-out check: the owner is never refused) |
| POST /v1/owner/tenants/{id}/sites, PUT /v1/owner/tenants/{id}/sites/{site} | branches, as the hospital's admin |
| POST /v1/owner/tenants/{id}/invitations, DELETE .../{inv} | invite the hospital's admins (the token once) |
| POST /v1/owner/tenants/{id}/support, POST .../support/{sid}/end | a support session (reason, minutes): its token |
| POST /v1/owner/tenants/{id}/history, DELETE .../history/{run}, POST .../training {run_id} | own model: uploads, training |
| GET /v1/owner/tenants/{id}/audit, GET /v1/owner/audit | a hospital's audit log; the owner console's own acts |
| GET /v1/owner/tenants/{id}/model | the hospital's own model: served versions, the last candidate and its comparison |
| POST /v1/owner/tenants/{id}/model/promote, /model/rollback | serve the candidate (409 `gate_failed` unless it passed), or go back |

Only an admin of the platform tenant (RCM_PLATFORM_TENANT) who came through the admin sign-in may call these
(403 `not_owner`). Every change is audit-logged and takes effect within a minute on every worker.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from typing import Literal

from fastapi import Depends, FastAPI, File, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, or_, select

from rcm.admin import invites, network, sso, support, training
from rcm.admin.org_settings import settings_payload
from rcm.api.admin_routes import (
    InvitationIn,
    NetworkIn,
    SiteIn,
    SitePatch,
    audit_rows,
    create_site,
    make_invitation,
    run_rows,
    session_payload,
    set_network,
    site_payload,
    update_site,
    upload_history,
)
from rcm.config.settings import secret_value
from rcm.db.dictation_models import ClinicalDictationEncounter
from rcm.db.models import (
    AuditLog,
    Batch,
    Invitation,
    Site,
    SsoConnection,
    Subscription,
    SupportSession,
    Tenant,
    TrainingRun,
    UserAccount,
)
from rcm.db.world_models import Claim, RecoveryPackage
from rcm.jsonutil import json_safe
from rcm.models.registry import Registry
from rcm.models.tenant_models import promote, rollback, status
from rcm.platform.accounts import AccountError, create_account
from rcm.platform.errors import ApiError
from rcm.platform.identity import User, create_token, require_owner
from rcm.platform.operations.entitlements import refuse_if_managed
from rcm.subscriptions.access import SERVICES, clear_cache, state_of, tenant_access
from rcm.subscriptions.notify import run_once

TENANT_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,39}$")
Service = Literal["recovery", "prior_auth", "claims", "documentation", "insights"]


class ServiceTerms(BaseModel):
    model_config = ConfigDict(extra="forbid")
    starts_on: date
    ends_on: date
    plan: Literal["trial", "standard", "enterprise"] = "standard"
    seats: int | None = Field(default=None, ge=1, le=100000)
    grace_days: int = Field(default=14, ge=0, le=90)
    suspended: bool = False
    note: str = Field(default="", max_length=300)
    # docs/ARCHITECTURE.md, "Access model": how many branches it covers (None = all), and the contract: price per month, how paid
    sites_limit: int | None = Field(default=None, ge=1, le=1000)
    monthly_price: float | None = Field(default=None, ge=0, le=10_000_000)
    billing: Literal["monthly", "annual"] | None = None

    @model_validator(mode="after")
    def _dates(self):
        if self.ends_on < self.starts_on:
            raise ValueError("ends_on is before starts_on")
        return self


class NewService(ServiceTerms):
    service: Service


class FirstAdmin(BaseModel):
    """The hospital's first admin: invited by e-mail (they choose their own user name and password), or made with a
    password here for a hospital run by Teriaq itself (the CLI does the same)."""

    model_config = ConfigDict(extra="forbid")
    username: str | None = Field(default=None, min_length=3, max_length=64)
    display_name: str | None = Field(default=None, max_length=100)
    email: str | None = Field(default=None, max_length=200)
    password: str | None = Field(default=None, min_length=1, max_length=256)

    @model_validator(mode="after")
    def _one_way(self):
        if self.password is None and not self.email:
            raise ValueError("invite the first admin by e-mail, or give a user name and a password")
        if self.password is not None and not self.username:
            raise ValueError("a password needs a user name")
        return self


Kind = Literal["hospital", "medical_complex", "clinic", "lab", "radiology", "group", "other"]


class NewTenant(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=2, max_length=40)
    name: str = Field(min_length=1, max_length=200)
    kind: Kind = "hospital"
    admin: FirstAdmin
    services: list[NewService] = Field(default_factory=list)


class SupportOpen(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=5, max_length=300)
    minutes: int = Field(default=60, ge=support.MIN_MINUTES, le=support.MAX_MINUTES)


class TrainIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: int


class ReminderRun(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dry_run: bool = False


def _registry(request: Request) -> Registry:
    service = request.app.state.service
    return service.registry if service is not None else Registry(request.app.state.settings.registry_dir)


def _model_summary(registry: Registry, tenant_id: str) -> dict:
    """In the hospitals list: served by its own model or the general one, and a candidate waiting."""
    try:
        now = status(registry, tenant_id)
    except Exception:  # a registry hiccup must not hide the hospitals list
        return {"own": False, "version": None, "candidate": False, "passed": None}
    report = now["report"] or {}
    waiting = bool(now["candidate"]) and now["candidate"] != now["production"]
    return {"own": now["own"], "version": (now["production"] or {}).get("full"), "candidate": waiting,
            "passed": report.get("passed") if waiting else None}


def _tenant_payload(db, tenant: Tenant, platform: str, today: date, registry: Registry | None = None) -> dict:
    rows = {r.service: r for r in db.scalars(select(Subscription).where(Subscription.tenant_id == tenant.id)).all()}
    access = tenant_access(db, tenant.id, today)
    people = db.scalars(select(UserAccount).where(UserAccount.tenant_id == tenant.id)).all()

    def count(model) -> int:
        return db.scalar(select(func.count()).select_from(model).where(model.tenant_id == tenant.id)) or 0

    services = []
    for service in SERVICES:
        if service not in access:
            continue
        item = access[service].as_dict(today)
        row = rows.get(service)
        item.update({"grace_days": row.grace_days if row else None, "note": row.note if row else "",
                     "suspended": bool(row and row.suspended_at), "sites_limit": row.sites_limit if row else None,
                     "site_ids": row.site_ids if row else None, "monthly_price": row.monthly_price if row else None,
                     "billing": row.billing if row else None})
        services.append(item)
    return json_safe({
        "id": tenant.id, "name": tenant.name, "kind": tenant.kind, "created_at": tenant.created_at,
        "platform": tenant.id == platform,
        "legacy": not rows, "services": services,
        "people": sum(1 for p in people if p.active),
        "admins": [{"id": p.id, "username": p.username, "display_name": p.display_name, "has_email": bool(p.email),
                    "mfa": bool(p.mfa_secret)} for p in people if p.role == "admin" and p.active],
        "usage": {"files": count(Batch), "claims": count(Claim), "packages": count(RecoveryPackage),
                  "dictations": count(ClinicalDictationEncounter)},
        "model": _model_summary(registry, tenant.id) if registry is not None else None,
    })


def _apply(row: Subscription, terms: ServiceTerms, who: str) -> None:
    row.starts_on, row.ends_on, row.plan, row.seats = terms.starts_on, terms.ends_on, terms.plan, terms.seats
    row.grace_days, row.note, row.updated_by = terms.grace_days, terms.note.strip(), who
    row.sites_limit, row.monthly_price, row.billing = terms.sites_limit, terms.monthly_price, terms.billing
    if row.site_ids and terms.sites_limit is not None and len(row.site_ids) > terms.sites_limit:
        row.site_ids = list(row.site_ids)[: terms.sites_limit]  # fewer branches bought: the first chosen stay
    if terms.suspended and row.suspended_at is None:
        row.suspended_at = datetime.now(UTC)
    elif not terms.suspended:
        row.suspended_at = None


def register_owner_routes(app: FastAPI) -> None:
    @app.get("/v1/owner/tenants")
    def list_tenants(request: Request, user: User = Depends(require_owner)):
        today = datetime.now(UTC).date()
        with request.app.state.sessions() as db:
            tenants = db.scalars(select(Tenant).order_by(Tenant.created_at.desc())).all()
            platform = request.app.state.settings.platform_tenant
            registry = _registry(request)
            return {"tenants": [_tenant_payload(db, t, platform, today, registry) for t in tenants],
                    "today": today.isoformat()}

    @app.post("/v1/owner/tenants", status_code=201)
    def create_tenant(body: NewTenant, request: Request, user: User = Depends(require_owner)):
        refuse_if_managed(request.app.state.settings)
        tenant_id = body.id.strip().lower()
        if not TENANT_ID.match(tenant_id):
            raise ApiError(422, "invalid_tenant", "The hospital code takes 2-40 lower-case letters, digits or dashes")
        with request.app.state.sessions() as db:
            if db.get(Tenant, tenant_id) is not None:
                raise ApiError(409, "tenant_exists", f"A hospital with the code {tenant_id} exists")
            db.add(Tenant(id=tenant_id, name=body.name.strip(), kind=body.kind))
            db.flush()
            invited = None
            if body.admin.password is None:  # the usual way: an invitation, so the owner never knows their password
                invited = make_invitation(db, request.app.state.settings, tenant_id,
                                          InvitationIn(email=body.admin.email or "", role="admin",
                                                       display_name=body.admin.display_name or ""), f"teriaq:{user.user_id}")
            else:
                try:
                    create_account(db, tenant_id=tenant_id, username=body.admin.username or "",
                                   password=body.admin.password, role="admin", created_by=user.user_id,
                                   display_name=body.admin.display_name, email=body.admin.email)
                except AccountError as exc:
                    raise ApiError(422, "invalid_account", str(exc)) from exc
            for terms in body.services:
                row = Subscription(tenant_id=tenant_id, service=terms.service)
                _apply(row, terms, user.user_id)
                db.add(row)
            db.add(AuditLog(tenant_id=tenant_id, user_id=f"teriaq:{user.user_id}", action="tenant_created", object_type="tenant",
                            object_id=tenant_id))
            db.commit()
            clear_cache()
            payload = _tenant_payload(db, db.get(Tenant, tenant_id), request.app.state.settings.platform_tenant,
                                      datetime.now(UTC).date())
            return {**payload, "invitation": invited} if invited else payload

    @app.put("/v1/owner/tenants/{tenant_id}/services/{service}")
    def set_service(tenant_id: str, service: Service, body: ServiceTerms, request: Request,
                    user: User = Depends(require_owner)):
        refuse_if_managed(request.app.state.settings)
        with request.app.state.sessions() as db:
            if db.get(Tenant, tenant_id) is None:
                raise ApiError(404, "not_found", "Hospital not found")
            row = db.scalar(select(Subscription).where(Subscription.tenant_id == tenant_id,
                                                       Subscription.service == service))
            if row is None:
                row = Subscription(tenant_id=tenant_id, service=service)
                db.add(row)
            _apply(row, body, user.user_id)
            db.add(AuditLog(tenant_id=tenant_id, user_id=f"teriaq:{user.user_id}", action="subscription_set",
                            object_type="subscription", object_id=service))
            db.commit()
            clear_cache()
            return json_safe(state_of(row, datetime.now(UTC).date()).as_dict(datetime.now(UTC).date()))

    @app.delete("/v1/owner/tenants/{tenant_id}/services/{service}", status_code=204)
    def remove_service(tenant_id: str, service: Service, request: Request, user: User = Depends(require_owner)):
        refuse_if_managed(request.app.state.settings)
        with request.app.state.sessions() as db:
            row = db.scalar(select(Subscription).where(Subscription.tenant_id == tenant_id,
                                                       Subscription.service == service))
            if row is None:
                raise ApiError(404, "not_found", "That service is not on this hospital's subscription")
            db.delete(row)
            db.add(AuditLog(tenant_id=tenant_id, user_id=f"teriaq:{user.user_id}", action="subscription_removed",
                            object_type="subscription", object_id=service))
            db.commit()
            clear_cache()

    @app.get("/v1/owner/tenants/{tenant_id}/model")
    def tenant_model(tenant_id: str, request: Request, user: User = Depends(require_owner)):
        now = status(_registry(request), tenant_id)
        with request.app.state.sessions() as db:
            return json_safe({**now, "summary": training.report_summary(now["report"]), "runs": run_rows(db, tenant_id)})

    @app.post("/v1/owner/tenants/{tenant_id}/model/{action}")
    def change_model(tenant_id: str, action: Literal["promote", "rollback"], request: Request,
                     user: User = Depends(require_owner)):
        registry = _registry(request)
        if action == "promote":
            report = status(registry, tenant_id)["report"]
            if not report or not report.get("passed"):
                raise ApiError(409, "gate_failed", "This model did not beat the general model on the hospital's data",
                               [{"reasons": (report or {}).get("reasons", ["no comparison yet"])}])
            try:
                promote(registry, tenant_id)
            except ValueError as exc:
                raise ApiError(409, "gate_failed", str(exc)) from exc
        else:
            rollback(registry, tenant_id)
        if request.app.state.service is not None:
            request.app.state.service.forget_tenant(tenant_id)  # this worker; others look the alias up within a minute
        with request.app.state.sessions() as db:
            db.add(AuditLog(tenant_id=tenant_id, user_id=f"teriaq:{user.user_id}", action=f"model_{action}", object_type="model",
                            object_id=tenant_id))
            db.commit()
        return json_safe(status(registry, tenant_id))

    def hospital(db, tenant_id: str) -> Tenant:
        tenant = db.get(Tenant, tenant_id)
        if tenant is None:
            raise ApiError(404, "not_found", "Hospital not found")
        return tenant

    @app.get("/v1/owner/tenants/{tenant_id}")
    def tenant_detail(tenant_id: str, request: Request, user: User = Depends(require_owner)):
        today = datetime.now(UTC).date()
        with request.app.state.sessions() as db:
            tenant = hospital(db, tenant_id)
            sites = db.scalars(select(Site).where(Site.tenant_id == tenant_id).order_by(Site.name)).all()
            invitations = db.scalars(select(Invitation).where(Invitation.tenant_id == tenant_id)
                                     .order_by(Invitation.id.desc()).limit(50)).all()
            sessions = db.scalars(select(SupportSession).where(SupportSession.tenant_id == tenant_id)
                                  .order_by(SupportSession.id.desc()).limit(20)).all()
            return json_safe({**_tenant_payload(db, tenant, request.app.state.settings.platform_tenant, today,
                                                _registry(request)),
                              "settings": settings_payload(tenant, db, request.app.state.settings.mfa_required),
                              "sites": [site_payload(s) for s in sites],
                              "invitations": [invites.payload(i) for i in invitations],
                              "support_sessions": [session_payload(s) for s in sessions],
                              "sso": sso.payload(db.scalar(select(SsoConnection).where(SsoConnection.tenant_id == tenant_id)))})

    @app.put("/v1/owner/tenants/{tenant_id}/network")
    def owner_network(tenant_id: str, body: NetworkIn, request: Request, user: User = Depends(require_owner)):
        with request.app.state.sessions() as db:
            out = set_network(db, hospital(db, tenant_id), body.mode, f"teriaq:{user.user_id}", None)
            db.commit()
        network.clear_cache()
        return out

    @app.post("/v1/owner/tenants/{tenant_id}/sites", status_code=201)
    def owner_add_site(tenant_id: str, body: SiteIn, request: Request, user: User = Depends(require_owner)):
        with request.app.state.sessions() as db:
            hospital(db, tenant_id)
            row = create_site(db, tenant_id, body, f"teriaq:{user.user_id}")
            db.commit()
            network.clear_cache()
            return json_safe(site_payload(row))

    @app.put("/v1/owner/tenants/{tenant_id}/sites/{site_id}")
    def owner_change_site(tenant_id: str, site_id: int, body: SitePatch, request: Request,
                          user: User = Depends(require_owner)):
        with request.app.state.sessions() as db:
            row = db.get(Site, site_id)
            if row is None or row.tenant_id != tenant_id:
                raise ApiError(404, "not_found", "Branch not found")
            update_site(db, row, body, f"teriaq:{user.user_id}", None)
            db.commit()
            network.clear_cache()
            return json_safe(site_payload(row))

    @app.post("/v1/owner/tenants/{tenant_id}/invitations", status_code=201)
    def owner_invite(tenant_id: str, body: InvitationIn, request: Request, user: User = Depends(require_owner)):
        with request.app.state.sessions() as db:
            hospital(db, tenant_id)
            out = make_invitation(db, request.app.state.settings, tenant_id, body, f"teriaq:{user.user_id}")
            db.commit()
            return out

    @app.delete("/v1/owner/tenants/{tenant_id}/invitations/{invitation_id}", status_code=204)
    def owner_revoke(tenant_id: str, invitation_id: int, request: Request, user: User = Depends(require_owner)):
        with request.app.state.sessions() as db:
            row = db.get(Invitation, invitation_id)
            if row is None or row.tenant_id != tenant_id:
                raise ApiError(404, "not_found", "Invitation not found")
            if row.revoked_at is None and row.accepted_at is None:
                row.revoked_at = datetime.now(UTC)
                db.add(AuditLog(tenant_id=tenant_id, user_id=f"teriaq:{user.user_id}", action="invitation_revoked",
                                object_type="invitation", object_id=str(row.id)))
                db.commit()

    @app.post("/v1/owner/tenants/{tenant_id}/support", status_code=201)
    def owner_support(tenant_id: str, body: SupportOpen, request: Request, user: User = Depends(require_owner)):
        settings = request.app.state.settings
        with request.app.state.sessions() as db:
            hospital(db, tenant_id)
            try:
                row = support.open_session(db, tenant_id, user.user_id, body.reason, body.minutes)
            except PermissionError as exc:
                raise ApiError(403, "support_not_allowed", "The hospital does not allow support access now") from exc
            db.commit()
            token = create_token(secret_value(settings.jwt_secret), f"support:{row.id}", tenant_id, "admin", minutes=body.minutes,
                                 console="admin", name=f"Teriaq support ({user.name or user.user_id})", support=row.id)
            return {**json_safe(session_payload(row)), "access_token": token, "expires_in": body.minutes * 60}

    @app.post("/v1/owner/tenants/{tenant_id}/support/{session_id}/end")
    def owner_end_support(tenant_id: str, session_id: int, request: Request, user: User = Depends(require_owner)):
        with request.app.state.sessions() as db:
            row = db.get(SupportSession, session_id)
            if row is None or row.tenant_id != tenant_id:
                raise ApiError(404, "not_found", "Support session not found")
            support.end_session(db, row, f"teriaq:{user.user_id}")
            db.commit()
            return json_safe(session_payload(row))

    @app.post("/v1/owner/tenants/{tenant_id}/history", status_code=201)
    async def owner_history(tenant_id: str, request: Request, file: UploadFile = File(...),
                            user: User = Depends(require_owner)):
        with request.app.state.sessions() as db:
            hospital(db, tenant_id)
        return await upload_history(request, tenant_id, file, f"teriaq:{user.user_id}")

    @app.post("/v1/owner/tenants/{tenant_id}/training", status_code=202)
    def owner_train(tenant_id: str, body: TrainIn, request: Request, user: User = Depends(require_owner)):
        from rcm.platform.privacy.policy import require_processing

        require_processing(request.app.state.sessions, request.app.state.settings, tenant_id, training=True)
        with request.app.state.sessions() as db:
            run = db.get(TrainingRun, body.run_id)
            if run is None or run.tenant_id != tenant_id:
                raise ApiError(404, "not_found", "No history with that number")
        try:
            training.start(request.app.state.sessions, body.run_id, f"teriaq:{user.user_id}",
                           request.app.state.settings.registry_dir, **request.app.state.training_options)
        except RuntimeError as exc:
            raise ApiError(409, "training_busy", "A training is already running; try again when it ends") from exc
        except LookupError as exc:
            raise ApiError(409, "training_state", "That history is not waiting to be trained") from exc
        return {"run_id": body.run_id, "status": "training"}

    @app.delete("/v1/owner/tenants/{tenant_id}/history/{run_id}", status_code=204)
    def owner_discard(tenant_id: str, run_id: int, request: Request, user: User = Depends(require_owner)):
        with request.app.state.sessions() as db:
            run = db.get(TrainingRun, run_id)
            if run is None or run.tenant_id != tenant_id or run.status != "uploaded":
                raise ApiError(404, "not_found", "No history waiting with that number")
            training.discard(db, run, f"teriaq:{user.user_id}")
            db.commit()

    @app.get("/v1/owner/tenants/{tenant_id}/audit")
    def owner_tenant_audit(tenant_id: str, request: Request, action: str | None = None, before: int | None = None,
                           limit: int = 50, user: User = Depends(require_owner)):
        with request.app.state.sessions() as db:
            hospital(db, tenant_id)
            return {"events": json_safe(audit_rows(db, tenant_id, action, before, limit))}

    @app.get("/v1/owner/audit")
    def owner_audit(request: Request, before: int | None = None, limit: int = 50, user: User = Depends(require_owner)):
        """What the owner console did, in every hospital (its acts are written as teriaq:<user> or by an owner)."""
        platform = request.app.state.settings.platform_tenant
        with request.app.state.sessions() as db:
            owners = db.scalars(select(UserAccount.username).where(UserAccount.tenant_id == platform)).all()
            query = select(AuditLog).where(or_(AuditLog.user_id.like("teriaq:%"), AuditLog.user_id.in_(owners)))
            if before:
                query = query.where(AuditLog.id < before)
            rows = db.scalars(query.order_by(AuditLog.id.desc()).limit(max(1, min(200, limit)))).all()
            return {"events": json_safe([{"id": r.id, "at": r.created_at, "tenant_id": r.tenant_id, "user": r.user_id,
                                          "action": r.action, "object_type": r.object_type, "object_id": r.object_id,
                                          "ip": r.ip, "detail": r.detail} for r in rows])}

    @app.post("/v1/owner/reminders/run")
    def run_reminders(body: ReminderRun, request: Request, user: User = Depends(require_owner)):
        sent = run_once(request.app.state.sessions, request.app.state.settings, dry_run=body.dry_run)
        return {"due": [{"tenant_id": n.tenant_id, "service": n.service, "kind": n.kind, "ends_on": n.ends_on.isoformat()}
                        for n in sent], "dry_run": body.dry_run}
