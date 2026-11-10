"""What a customer bought and how it is priced (docs/ARCHITECTURE.md, "Access model").

| Method & path | Who | Notes |
|---|---|---|
| GET /v1/owner/pricing; PUT /v1/owner/pricing | owner | the price book: "from" prices per service per branch, discounts |
| POST /v1/owner/pricing/quote | owner | {selection: {service: branches}, billing} or {offer, branches, billing}: the smart price |
| PUT /v1/owner/tenants/{id} | owner | {name?, kind?}: the organization's name and kind |
| GET /v1/admin/subscription | admin, branch admin | each service: state, dates, branches bought and covered, seats, price |
| PUT /v1/admin/subscription/{service}/sites | admin | {site_ids}: which branches the service covers (within what was bought) |
| PUT /v1/admin/settings/recovery | admin | {four_eyes}: the preparer of a package may not approve it |
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import Depends, FastAPI, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from rcm.admin import branches
from rcm.api.owner_routes import Kind, require_owner
from rcm.config.settings import PROFILE_SERVICES, ProductProfile
from rcm.db.models import AuditLog, Site, Subscription, Tenant, UserAccount
from rcm.jsonutil import json_safe
from rcm.platform.errors import ApiError
from rcm.platform.identity import User, require_manager, require_role
from rcm.recovery_agent.triage import recovery_settings
from rcm.subscriptions import pricing, roles
from rcm.subscriptions.access import clear_cache, tenant_access

Service = Literal["recovery", "prior_auth", "claims", "documentation", "insights"]


class QuoteIn(BaseModel):
    """A selection of services with their branches, or one of the two offers for a number of branches."""

    model_config = ConfigDict(extra="forbid")
    selection: dict[str, int] = Field(default_factory=dict)
    offer: Literal["recover", "prevent"] | None = None
    branches: int = Field(default=1, ge=1, le=500)
    billing: Literal["monthly", "annual"] = "monthly"


class TenantPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=200)
    kind: Kind | None = None


class SitesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    site_ids: list[int] = Field(max_length=1000)


class RecoverySettingsIn(BaseModel):
    """Only the fields sent change: four eyes, the small-line threshold (SAR) and the output mode (copy-paste and a
    merged PDF for a portal, or the NPHIES messages for an integration team)."""

    model_config = ConfigDict(extra="forbid")
    four_eyes: bool | None = None
    small_sar: float | None = Field(default=None, ge=0, le=100_000)
    output: Literal["portal", "fhir"] | None = None
    attachment_mb: float | None = Field(default=None, ge=0.5, le=50)  # the largest file the payer's portal takes
    mn_floor: float | None = Field(default=None, ge=0, le=100_000)  # under it a necessity line never goes to a doctor
    # the clinical reviewer (C38, C51): shadow (its verdict kept, not shown) or supervised (shown to the claims
    # physician as a trial, whose verdict on each line is kept); never more before the release gate
    reviewer: Literal["shadow", "supervised"] | None = None


def four_eyes_on(db, tenant_id: str) -> bool:
    tenant = db.get(Tenant, tenant_id)
    return bool(((tenant.config_json or {}).get("recovery") or {}).get("four_eyes")) if tenant is not None else False


def subscription_view(db, tenant_id: str, *, profile: ProductProfile = "suite", allow_legacy: bool = True) -> dict:
    """What the organization bought, service by service, with the branches each covers now."""
    access = tenant_access(db, tenant_id, allow_legacy=allow_legacy)
    rows = {r.service: r for r in db.scalars(select(Subscription).where(Subscription.tenant_id == tenant_id))}
    sites = db.scalars(select(Site).where(Site.tenant_id == tenant_id).order_by(Site.id)).all()
    people = db.scalars(select(UserAccount).where(UserAccount.tenant_id == tenant_id, UserAccount.active.is_(True))).all()
    services = []
    for service, a in access.items():
        if service not in PROFILE_SERVICES[profile]:
            continue
        row = rows.get(service)
        covered = branches.covered(db, tenant_id, [service])
        users = sum(1 for p in people if (mine := roles.services_of(p.role, p.service_roles, p.services)) is None
                    or service in mine)
        services.append(json_safe({
            **a.as_dict(date.today()), "sites_limit": row.sites_limit if row else None, "site_ids": row.site_ids if row else None,
            "covered": None if covered is None else sorted(covered), "people": users,
            "monthly_price": row.monthly_price if row else None, "billing": row.billing if row else None}))
    tenant = db.get(Tenant, tenant_id)
    return {"services": services, "sites": [{"id": s.id, "name": s.name, "active": s.active} for s in sites],
            "recovery": recovery_settings(db, tenant_id),
            "kind": tenant.kind if tenant is not None else "hospital"}


def register_plan_routes(app: FastAPI) -> None:
    def view(request: Request, db, tenant_id: str) -> dict:
        settings = request.app.state.settings
        return subscription_view(db, tenant_id, profile=settings.product_profile,
                                 allow_legacy=settings.product_profile == "suite" or settings.env != "prod")

    # ---- the owner: the price book, quotes, the organization itself ---------------------------------------------

    @app.get("/v1/owner/pricing")
    def get_pricing(request: Request, user: User = Depends(require_owner)):
        with request.app.state.sessions() as db:
            return pricing.load(db).as_dict()

    @app.put("/v1/owner/pricing")
    def put_pricing(body: dict, request: Request, user: User = Depends(require_owner)):
        try:
            book = pricing.PriceBook.from_dict(body)
        except pricing.PricingError as exc:
            raise ApiError(422, "invalid_pricing", str(exc)) from exc
        with request.app.state.sessions() as db:
            pricing.save(db, book, f"teriaq:{user.user_id}")
            db.add(AuditLog(tenant_id=user.tenant_id, user_id=f"teriaq:{user.user_id}", action="pricing_set",
                            object_type="pricing", object_id="book"))
            db.commit()
            return book.as_dict()

    @app.post("/v1/owner/pricing/quote")
    def quote(body: QuoteIn, request: Request, user: User = Depends(require_owner)):
        with request.app.state.sessions() as db:
            book = pricing.load(db)
        try:
            selection = pricing.offer_selection(body.offer, body.branches) if body.offer else body.selection
            return pricing.quote(book, selection, body.billing)
        except pricing.PricingError as exc:
            raise ApiError(422, "invalid_pricing", str(exc)) from exc

    @app.put("/v1/owner/tenants/{tenant_id}")
    def change_tenant(tenant_id: str, body: TenantPatch, request: Request, user: User = Depends(require_owner)):
        with request.app.state.sessions() as db:
            tenant = db.get(Tenant, tenant_id)
            if tenant is None:
                raise ApiError(404, "not_found", "Organization not found")
            if body.name is not None:
                tenant.name = body.name.strip()
            if body.kind is not None:
                tenant.kind = body.kind
            db.add(AuditLog(tenant_id=tenant_id, user_id=f"teriaq:{user.user_id}", action="tenant_changed",
                            object_type="tenant", object_id=tenant_id))
            db.commit()
            return {"id": tenant.id, "name": tenant.name, "kind": tenant.kind}

    # ---- the organization's admin: what was bought, and which branches each service covers -------------------

    @app.get("/v1/admin/subscription")
    def my_subscription(request: Request, user: User = Depends(require_manager)):
        with request.app.state.sessions() as db:
            return view(request, db, user.tenant_id)

    @app.put("/v1/admin/subscription/{service}/sites")
    def choose_sites(service: Service, body: SitesIn, request: Request, user: User = Depends(require_role("admin"))):
        if service not in PROFILE_SERVICES[request.app.state.settings.product_profile]:
            raise ApiError(403, "service_unavailable", "This service is not enabled on this deployment")
        with request.app.state.sessions() as db:
            row = db.scalar(select(Subscription).where(Subscription.tenant_id == user.tenant_id,
                                                       Subscription.service == service))
            if row is None:
                raise ApiError(404, "not_found", "Your organization does not subscribe to this service")
            chosen = list(dict.fromkeys(int(s) for s in body.site_ids))
            active = set(db.scalars(select(Site.id).where(Site.tenant_id == user.tenant_id, Site.active.is_(True))))
            if any(s not in active for s in chosen):
                raise ApiError(422, "invalid_site", "One of those is not an open branch of this organization")
            if row.sites_limit is None:
                raise ApiError(409, "sites_all", "This service covers every branch already")
            if len(chosen) > row.sites_limit:
                raise ApiError(409, "sites_limit", f"Your subscription covers {row.sites_limit} branches",
                               [{"sites_limit": row.sites_limit}])
            row.site_ids = chosen
            db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="subscription_sites",
                            object_type="subscription", object_id=service, detail={"sites": len(chosen)}))
            db.commit()
            clear_cache()
            return view(request, db, user.tenant_id)

    @app.put("/v1/admin/settings/recovery")
    def put_recovery_settings(body: RecoverySettingsIn, request: Request, user: User = Depends(require_role("admin"))):
        with request.app.state.sessions() as db:
            tenant = db.get(Tenant, user.tenant_id)
            if tenant is None:
                raise ApiError(404, "not_found", "Organization not found")
            config = dict(tenant.config_json or {})
            changed = body.model_dump(exclude_none=True)
            config["recovery"] = {**(config.get("recovery") or {}), **changed}
            tenant.config_json = config
            db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id,
                            action="four_eyes" if set(changed) == {"four_eyes"} else "recovery_settings",
                            object_type="tenant", object_id=user.tenant_id, detail=changed))
            db.commit()
            return recovery_settings(db, user.tenant_id)
