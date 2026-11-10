"""Who manages whom (docs/ARCHITECTURE.md, "Access model"): an organization admin manages everyone; a branch admin manages the staff
of their own branches only.

A branch admin's people are the accounts limited to branches that are all theirs, with a staff role (viewer or
operator). A branch admin can invite and change only such people, never make an admin or a branch admin, and never
give access beyond their own branches.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from rcm.db.models import UserAccount
from rcm.platform.errors import ApiError

STAFF = ("viewer", "operator")
Scope = frozenset[int] | None  # None: the whole organization (an admin)


def scope(db: Session, user) -> Scope:
    if user.role == "admin":
        return None
    account = db.scalar(select(UserAccount).where(UserAccount.username == user.user_id))
    sites = frozenset(int(s) for s in (account.sites or [])) if account is not None else frozenset()
    if user.role != "branch_admin" or not sites:
        raise ApiError(403, "forbidden", "Requires an administrator")
    return sites


def manages(where: Scope, account: UserAccount) -> bool:
    if where is None:
        return True
    sites = account.sites or []
    return account.role in STAFF and bool(sites) and {int(s) for s in sites} <= where


def check_grant(where: Scope, role: str, sites: list[int] | None) -> None:
    """A branch admin gives only staff roles, and only within their branches."""
    if where is None:
        return
    if role not in STAFF:
        raise ApiError(403, "branch_scope", "A branch admin can give staff roles only")
    if not sites or not set(int(s) for s in sites) <= where:
        raise ApiError(403, "branch_scope", "Choose branches that are yours")
