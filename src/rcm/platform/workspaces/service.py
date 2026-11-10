"""Ownership invariants apply to team edits and credential recovery, independently of HTTP composition."""
from rcm.db.models import UserAccount
from rcm.platform.errors import ApiError
from rcm.platform.workspaces.models import WorkspaceOwner


def protect_owner(db, row: UserAccount, role: str | None, active: bool | None) -> None:
    owner = db.get(WorkspaceOwner, row.tenant_id)
    if owner and owner.account_id == row.id and (role not in (None, "admin") or active is False):
        raise ApiError(409, "workspace_owner", "Transfer workspace ownership before disabling or demoting its owner")


def protect_owner_credentials(db, row: UserAccount, actor: str) -> None:
    owner = db.get(WorkspaceOwner, row.tenant_id)
    if owner and owner.account_id == row.id and row.username != actor:
        raise ApiError(409, "workspace_owner_credentials", "Use the platform operator's audited recovery for the workspace owner")
