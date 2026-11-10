"""Invitations: how a person joins a hospital (docs/SECURITY.md, "Invitations"). The inviter (the hospital's admin, or Teriaq's owner for a
hospital's first admin) chooses the role, services and branches; the person opens a one-time link, picks a user name
and sets their own password, so nobody else ever knows it. The link's token is kept only as an HMAC.
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from rcm.db.models import AuditLog, Invitation, Site, Tenant
from rcm.platform.accounts import AccountError, check_email, create_account
from rcm.platform.hashing import hash_identifier
from rcm.subscriptions import roles
from rcm.subscriptions.access import SERVICES

DAYS = 7
PREFIX = "tq_inv_"


def token_hash(token: str, secret: str) -> str:
    return hash_identifier(token.strip(), f"{secret}:invitation")


def state(row: Invitation, now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)
    expires = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=UTC)
    if row.revoked_at is not None:
        return "revoked"
    if row.accepted_at is not None:
        return "accepted"
    return "expired" if expires <= now else "pending"


def payload(row: Invitation) -> dict:
    return {"id": row.id, "email": row.email, "display_name": row.display_name, "role": row.role,
            "services": row.services, "sites": row.sites, "service_roles": row.service_roles, "prefix": row.prefix,
            "state": state(row),
            "expires_at": row.expires_at, "created_by": row.created_by, "created_at": row.created_at,
            "accepted_at": row.accepted_at}


def _sites(db: Session, tenant_id: str, sites: list[int] | None) -> list[int] | None:
    if sites is None:
        return None
    known = set(db.scalars(select(Site.id).where(Site.tenant_id == tenant_id, Site.active.is_(True))).all())
    unknown = [s for s in sites if s not in known]
    if unknown:
        raise AccountError(f"branch {unknown[0]} is not one of this hospital's branches")
    return list(dict.fromkeys(sites))


def create(db: Session, *, tenant_id: str, email: str, role: str, created_by: str, secret: str,
           display_name: str = "", services: list[str] | None = None, sites: list[int] | None = None,
           days: int = DAYS, service_roles: dict | None = None) -> tuple[Invitation, str]:
    """The invitation and its token (shown once; the link is `<platform>/invite/<token>`)."""
    if role not in ("viewer", "operator", "branch_admin", "admin"):
        raise AccountError(f"unknown role {role!r}")
    if role == "branch_admin" and not sites:
        raise AccountError("a branch admin needs the branches they manage")
    try:
        service_roles = roles.clean(service_roles)
    except roles.RoleError as exc:
        raise AccountError(str(exc)) from exc
    if service_roles is not None and role == "viewer":
        role = "operator"  # service roles decide what the person may do
    address = check_email(email)
    if not address:
        raise AccountError("an invitation needs an e-mail address")
    if services is not None and any(s not in SERVICES for s in services):
        raise AccountError("unknown service")
    token = PREFIX + secrets.token_urlsafe(24)
    row = Invitation(tenant_id=tenant_id, email=address, display_name=display_name.strip()[:100], role=role,
                     services=None if services is None else list(dict.fromkeys(services)),
                     sites=_sites(db, tenant_id, sites), service_roles=service_roles, prefix=token[: len(PREFIX) + 4],
                     token_hash=token_hash(token, secret), created_by=created_by,
                     expires_at=datetime.now(UTC) + timedelta(days=max(1, min(30, days))))
    db.add(row)
    db.flush()
    db.add(AuditLog(tenant_id=tenant_id, user_id=created_by, action="invitation_created", object_type="invitation",
                    object_id=str(row.id), detail={"role": role}))
    return row, token


def find(db: Session, token: str, secret: str) -> Invitation | None:
    return db.scalar(select(Invitation).where(Invitation.token_hash == token_hash(token, secret)))


def preview(db: Session, row: Invitation) -> dict:
    tenant = db.get(Tenant, row.tenant_id)
    return {"hospital": tenant.name if tenant else row.tenant_id, "email": row.email, "display_name": row.display_name,
            "role": row.role, "state": state(row), "expires_at": row.expires_at}


def accept(db: Session, row: Invitation, *, username: str, password: str, display_name: str | None):
    """The person's account, made from the invitation (the role, services and branches it carries)."""
    if state(row) != "pending":
        raise AccountError(f"this invitation is {state(row)}")
    account = create_account(db, tenant_id=row.tenant_id, username=username, password=password, role=row.role,
                             created_by=f"invitation:{row.id}", display_name=(display_name or row.display_name or None),
                             email=row.email, services=row.services)
    account.sites = row.sites
    account.service_roles = row.service_roles
    row.accepted_at, row.account_id = datetime.now(UTC), account.id
    db.add(AuditLog(tenant_id=row.tenant_id, user_id=account.username, action="invitation_accepted",
                    object_type="invitation", object_id=str(row.id)))
    return account
