"""Each branch's own data (docs/ARCHITECTURE.md, "Tenants and branches").

A file of requests and a file of claims belong to the branch they were uploaded for (`site_id`; none = the whole
organization, the state of everything uploaded before branches). What is built on them follows: the Insights of the
answer files, the recovery queue of the claims.

Two things narrow what one sees, and both apply:

- the person: someone limited to some branches (their account's `sites`) sees and uploads only those branches' data;
  with one branch their uploads go there without asking, with several they choose. An administrator, or someone not
  limited, sees the whole organization (and can filter to one branch);
- the subscription: a service bought for some branches (`subscriptions.sites_limit` / `site_ids`) covers only those.
  Data filed for the whole organization stays visible to people who see every branch (`UNASSIGNED` in a scope).

A hospital system's API key bound to a branch is that branch; Teriaq's support sessions never reach data at all.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from rcm.db.models import ApiKey, Site, Subscription, UserAccount
from rcm.platform.errors import ApiError

Reach = frozenset[int] | None  # the branches whose data one may see; None = all of the organization's
UNASSIGNED = 0  # in a scope: data filed for the whole organization (no branch) is visible too


def covered(db: Session, tenant_id: str, services: Iterable[str]) -> Reach:
    """The branches these services are bought for (None = all): each subscription's chosen branches, or, until its
    admin chooses, its first branches by age; a legacy tenant (no subscriptions) has every branch."""
    rows = db.scalars(select(Subscription).where(Subscription.tenant_id == tenant_id,
                                                 Subscription.service.in_(list(services)))).all()
    if not rows or any(r.sites_limit is None for r in rows):
        return None
    active = [s.id for s in db.scalars(select(Site).where(Site.tenant_id == tenant_id, Site.active.is_(True))
                                       .order_by(Site.id))]
    out: set[int] = set()
    for r in rows:
        chosen = [int(s) for s in (r.site_ids or []) if int(s) in active]
        out.update(chosen[: r.sites_limit] if r.site_ids else active[: r.sites_limit])
    return frozenset(out)


def reach(db: Session, user, services: Iterable[str] | None = None) -> Reach:
    """What `user` may see of these services' data (the person's branches within the services' branches)."""
    person = _person(db, user)
    if services is None or user.support is not None:
        return person
    bought = covered(db, user.tenant_id, services)
    if bought is None:
        return person
    if person is None:
        return bought | {UNASSIGNED}
    return person & bought


def _person(db: Session, user) -> Reach:
    if user.support is not None or user.role == "admin" or user.user_id.startswith("demo:"):
        return None
    if getattr(user, "key_id", None) is not None:
        return frozenset([user.site_id]) if user.site_id is not None else None
    if user.user_id.startswith("key:"):
        key = db.scalar(select(ApiKey).where(ApiKey.tenant_id == user.tenant_id,
                                             ApiKey.prefix == user.user_id.removeprefix("key:")))
        return frozenset([key.site_id]) if key is not None and key.site_id is not None else None
    account = db.scalar(select(UserAccount).where(UserAccount.username == user.user_id))
    if account is None or account.tenant_id != user.tenant_id or not account.sites:
        return None
    return frozenset(int(s) for s in account.sites)


def visible(site_id: int | None, scope: Reach) -> bool:
    return scope is None or (UNASSIGNED if site_id is None else site_id) in scope


def clause(column, scope: Reach):
    """A query condition for a scope (None when every row is visible)."""
    if scope is None:
        return None
    ids = sorted(s for s in scope if s != UNASSIGNED)
    return or_(column.in_(ids), column.is_(None)) if UNASSIGNED in scope else column.in_(ids)


def narrow(scope: Reach, site: int | None) -> Reach:
    """The branches a list shows: the one asked for (when it is within reach), else all those within reach."""
    if site is None:
        return scope
    if scope is not None and site not in scope:
        raise ApiError(403, "site_scope", "That branch is not one of yours")
    return frozenset([site])


def upload_site(db: Session, tenant_id: str, scope: Reach, asked: int | None) -> int | None:
    """The branch an upload belongs to: the one asked for (an active branch of the organization, within reach);
    else the only branch within reach; with several, the person must choose; None = the whole organization."""
    if asked is not None:
        site = db.get(Site, asked)
        if site is None or site.tenant_id != tenant_id or not site.active:
            raise ApiError(422, "invalid_site", "That branch is not one of this organization's")
        if scope is not None and asked not in scope:
            raise ApiError(403, "site_scope", "That branch is not one of yours")
        return asked
    if scope is None:
        return None
    real = sorted(s for s in scope if s != UNASSIGNED)
    if len(real) == 1:
        return real[0]
    if not real and UNASSIGNED in scope:
        return None  # an organization with no branches yet
    raise ApiError(422, "site_required", "Choose which of your branches this file belongs to")


def scope_of(request, user, services: Iterable[str] | None = None) -> Reach:
    with request.app.state.sessions() as db:
        return reach(db, user, services)


def guard_claim(request, user, claim_ref: str, services: Iterable[str] = ("claims", "recovery")) -> None:
    """404 for a claim of a branch outside the person's reach (as if it did not exist)."""
    from rcm.db.world_models import Claim

    with request.app.state.sessions() as db:
        scope = reach(db, user, services)
        if scope is None:
            return
        site = db.scalar(select(Claim.site_id).where(Claim.tenant_id == user.tenant_id, Claim.claim_ref == claim_ref))
        exists = db.scalar(select(Claim.id).where(Claim.tenant_id == user.tenant_id, Claim.claim_ref == claim_ref))
        if exists is not None and not visible(site, scope):
            raise ApiError(404, "not_found", "Claim not found")


def guard_package(request, user, package_id: int) -> None:
    from rcm.db.world_models import RecoveryPackage

    with request.app.state.sessions() as db:
        row = db.get(RecoveryPackage, package_id)
        ref = row.claim_ref if row is not None and row.tenant_id == user.tenant_id else None
    if ref is None:
        raise ApiError(404, "not_found", "Claim or reply not found")
    guard_claim(request, user, ref, ("recovery",))
