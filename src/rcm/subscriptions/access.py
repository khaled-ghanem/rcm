"""Who may use which service: the tenant's subscriptions, then each person's services (docs/ARCHITECTURE.md).

Every API route belongs to a service (or to none: sign-in, `/v1/me`, the admin pages). `enforce` runs inside
`current_user`, so every authenticated call is checked in one place, for people and for API keys alike:

* the tenant must have the service: active or trial; read-only (GET) during the grace days after the end date;
  nothing when scheduled, expired or suspended. A route shared by several services needs any one of them.
* a person whose account lists services may use only those (the hospital admin's choice), and with their role in each
  service high enough for the call (rcm.subscriptions.roles; docs/ARCHITECTURE.md, "Access model").

A tenant with no subscription rows is a legacy or development tenant: its services come from
`tenants.config_json["products"]` (all of them when unset) and never expire. Lookups are cached for a minute, so a
change reaches every worker within that minute (`clear_cache` at once on this one).
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from rcm.db.models import Subscription, Tenant, UserAccount
from rcm.subscriptions import roles

SERVICES = ("recovery", "prior_auth", "claims", "documentation", "insights")
CACHE_SECONDS = 60.0
USABLE = ("active", "trial", "grace")  # states in which a service shows in the app

# (method or "*", path pattern, the services any one of which opens it). First match wins; no match = no service.
ROUTES: list[tuple[str, re.Pattern[str], frozenset[str]]] = [
    (m, re.compile(p), frozenset(s)) for m, p, s in [
        ("*", r"^/v1/recovery/", {"recovery"}),
        ("*", r"^/v1/outcomes/recovery/", {"recovery"}),
        ("*", r"^/v1/outcomes/", {"insights"}),
        ("POST", r"^/v1/claims/check$", {"claims"}),
        ("POST", r"^/v1/claims/[^/]+/check$", {"claims"}),
        ("*", r"^/v1/claims(/|$)", {"claims", "recovery"}),  # the claims data feeds both
        ("*", r"^/v1/dictation/", {"documentation"}),
        ("*", r"^/v1/codes/", {"claims", "documentation", "prior_auth"}),
        ("*", r"^/v1/admin/kb/", {"recovery", "claims", "prior_auth"}),
        ("*", r"^/v1/score$", {"prior_auth"}),
        ("*", r"^/v1/(mapping|review|reference)(/|$)", {"prior_auth"}),
        ("*", r"^/v1/admin/(rules|member-history)(/|$)", {"prior_auth"}),
        ("*", r"^/v1/batches(/|$)", {"prior_auth", "insights"}),  # audit files and payer answer files
    ]
]


def services_for(method: str, path: str) -> frozenset[str] | None:
    for want, pattern, services in ROUTES:
        if (want == "*" or want == method) and pattern.search(path):
            return services
    return None


@dataclass(frozen=True)
class Access:
    service: str
    state: str  # active | trial | grace | scheduled | expired | suspended
    starts_on: date | None = None
    ends_on: date | None = None
    grace_until: date | None = None
    plan: str = "standard"
    seats: int | None = None

    @property
    def usable(self) -> bool:
        return self.state in USABLE

    @property
    def read_only(self) -> bool:
        return self.state == "grace"

    def days_left(self, today: date) -> int | None:
        return None if self.ends_on is None else (self.ends_on - today).days

    def as_dict(self, today: date) -> dict:
        return {"service": self.service, "state": self.state, "plan": self.plan, "seats": self.seats,
                "starts_on": self.starts_on, "ends_on": self.ends_on, "grace_until": self.grace_until,
                "days_left": self.days_left(today), "read_only": self.read_only}


def state_of(row: Subscription, today: date) -> Access:
    grace_until = row.ends_on + timedelta(days=max(0, row.grace_days))
    if row.suspended_at is not None:
        state = "suspended"
    elif today < row.starts_on:
        state = "scheduled"
    elif today <= row.ends_on:
        state = "trial" if row.plan == "trial" else "active"
    elif today <= grace_until:
        state = "grace"
    else:
        state = "expired"
    return Access(row.service, state, row.starts_on, row.ends_on, grace_until, row.plan, row.seats)


def legacy_services(config: dict | None) -> list[str]:
    """The services of a tenant without subscriptions: its config's list (all when unset). "claims" included recovery
    before recovery became a service of its own."""
    listed = (config or {}).get("products")
    if not isinstance(listed, list):
        return list(SERVICES)
    if "claims" in listed and "recovery" not in listed:
        listed = [*listed, "recovery"]
    return [s for s in SERVICES if s in listed]


def tenant_access(db: Session, tenant_id: str, today: date | None = None, *, allow_legacy: bool = True) -> dict[str, Access]:
    """Every service of the tenant with its state (legacy tenants: their configured services, always active)."""
    today = today or datetime.now(UTC).date()
    rows = db.scalars(select(Subscription).where(Subscription.tenant_id == tenant_id)).all()
    if rows:
        return {r.service: state_of(r, today) for r in rows if r.service in SERVICES}
    if not allow_legacy:
        return {}
    tenant = db.get(Tenant, tenant_id)
    return {s: Access(s, "active") for s in legacy_services(tenant.config_json if tenant is not None else None)}


@dataclass(frozen=True)
class Person:
    """What the access check needs of an account: its role, the services it lists and its role in each service."""

    role: str
    services: list[str] | None
    service_roles: dict[str, str] | None

    def role_in(self, service: str) -> str | None:
        return roles.effective(self.role, self.service_roles, self.services, service)


def person(db: Session, user_id: str) -> Person | None:
    row = db.scalar(select(UserAccount).where(UserAccount.username == user_id))
    if row is None:
        return None
    services = [s for s in row.services if s in SERVICES] if isinstance(row.services, list) else None
    return Person(row.role, services, row.service_roles if isinstance(row.service_roles, dict) else None)


def person_services(db: Session, user_id: str) -> list[str] | None:
    """The services an account is limited to; None when it may use all of its tenant's (or is not an account)."""
    p = person(db, user_id)
    return roles.services_of(p.role, p.service_roles, p.services) if p is not None else None


_cache: dict[tuple[str, str], tuple[float, object]] = {}


def _cached(kind: str, key: str, load):
    now = time.monotonic()
    hit = _cache.get((kind, key))
    if hit is None or now - hit[0] > CACHE_SECONDS:
        hit = (now, load())
        _cache[(kind, key)] = hit
    return hit[1]


def clear_cache() -> None:
    _cache.clear()


def visible_services(sessions: sessionmaker[Session], tenant_id: str, user_id: str, *,
                     allow_legacy: bool = True) -> tuple[dict[str, Access], list[str]]:
    """The tenant's access by service, and the services this person sees in the app (usable and assigned to them)."""
    with sessions() as db:
        access = tenant_access(db, tenant_id, allow_legacy=allow_legacy)
        mine = person_services(db, user_id)
    shown = [s for s in SERVICES if s in access and access[s].usable and (mine is None or s in mine)]
    return access, shown


def service_roles_of(sessions: sessionmaker[Session], user, services: list[str]) -> dict[str, str]:
    """This person's role in each of these services (an API key or a demo acts with its session role)."""
    with sessions() as db:
        p = person(db, user.user_id)
    if p is None:
        p = Person("admin" if user.role == "admin" else "viewer" if user.role == "viewer" else "operator", None, None)
    return {s: r for s in services if (r := p.role_in(s)) is not None}


def desks_of(sessions: sessionmaker[Session], user) -> frozenset[str]:
    """The Denial Recovery desks this person decides (rcm.subscriptions.roles.desks)."""
    with sessions() as db:
        p = person(db, user.user_id)
    if p is None:
        p = Person("admin" if user.role == "admin" else "viewer" if user.role == "viewer" else "operator", None, None)
    return roles.desks(p.role, p.service_roles, p.services)


def enforce(request: Request, user) -> None:
    """Refuse a call to a service the tenant does not have (or not now), or that this person was not given."""
    from rcm.api.security import ApiError  # the security module imports this one

    services = services_for(request.method, request.url.path)
    if services is None:
        return
    from rcm.api.products import PROFILE_SERVICES

    settings = request.app.state.settings
    services = services & PROFILE_SERVICES[settings.product_profile]
    if not services:
        raise ApiError(403, "service_unavailable", "This service is not enabled on this deployment")
    sessions = request.app.state.sessions
    allow_legacy = settings.product_profile == "suite" or settings.env != "prod"
    access: dict[str, Access] = _load_tenant(sessions, user.tenant_id, allow_legacy=allow_legacy)
    have = [access[s] for s in services if s in access]
    if not any(a.usable for a in have):
        ended = [a for a in have if a.state == "expired"]
        if ended:
            raise ApiError(402, "subscription_expired", "This service's subscription has ended",
                           [{"service": a.service, "ended_on": a.ends_on.isoformat()} for a in ended if a.ends_on])
        if any(a.state == "suspended" for a in have):
            raise ApiError(403, "subscription_suspended", "This service is suspended for your organization")
        raise ApiError(403, "service_not_subscribed", "Your organization does not subscribe to this service",
                       [{"services": sorted(services)}])
    if request.method not in ("GET", "HEAD", "OPTIONS") and all(a.read_only for a in have if a.usable):
        raise ApiError(402, "subscription_read_only",
                       "The subscription has ended: you can still view and export, but not change anything")
    if user.user_id.startswith(("key:", "demo:")) or user.support is not None:
        return
    account = getattr(request.state, "account", None)
    who: Person | None = (Person(account.role, account.services, account.service_roles) if account is not None else
                         _cached("person", user.user_id, lambda: _load_person(sessions, user.user_id)))
    if who is None:
        return
    usable = [s for s in services if s in access and access[s].usable]
    held = {s: who.role_in(s) for s in usable}
    if not any(r is not None for r in held.values()):
        raise ApiError(403, "service_not_assigned", "Your administrator has not given you this service")
    if not any(roles.level(s, r) >= roles.needed(request.method, request.url.path, s) for s, r in held.items()):
        raise ApiError(403, "service_role", "Your role in this service does not allow this",
                       [{"service": s, "role": r} for s, r in held.items() if r is not None])


def _load_tenant(sessions: sessionmaker[Session], tenant_id: str, *, allow_legacy: bool = True) -> dict[str, Access]:
    with sessions() as db:
        return tenant_access(db, tenant_id, allow_legacy=allow_legacy)


def _load_person(sessions: sessionmaker[Session], user_id: str) -> Person | None:
    with sessions() as db:
        return person(db, user_id)


class SeatsFull(Exception):
    def __init__(self, service: str, seats: int) -> None:
        super().__init__(f"{service}: {seats} seats")
        self.service, self.seats = service, seats


def check_people(db: Session, tenant_id: str, today: date | None = None) -> None:
    """Raise SeatsFull when more active people may use a service than its subscription allows (a person without a
    list may use every service, so counts in each)."""
    access = tenant_access(db, tenant_id, today)
    people = db.scalars(select(UserAccount).where(UserAccount.tenant_id == tenant_id, UserAccount.active.is_(True))).all()
    for service, a in access.items():
        if a.seats is not None:
            using = sum(1 for p in people if (mine := roles.services_of(p.role, p.service_roles, p.services)) is None
                        or service in mine)
            if using > a.seats:
                raise SeatsFull(service, a.seats)


def check_assignable(db: Session, tenant_id: str, services: list[str] | None) -> None:
    """A person can be given only services the tenant has (ValueError naming the first one it does not)."""
    if services is None:
        return
    have = tenant_access(db, tenant_id)
    for s in services:
        if s not in have:
            raise ValueError(s)
