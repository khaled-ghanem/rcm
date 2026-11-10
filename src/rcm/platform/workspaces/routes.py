"""Recovery teams use the existing tenant boundary; ownership and transfers have explicit, audited rules."""

from __future__ import annotations

import time
from datetime import UTC, datetime

from fastapi import Depends, FastAPI, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from rcm.admin import mfa
from rcm.config.settings import secret_value
from rcm.db.models import AuditLog, Tenant, UserAccount
from rcm.platform.accounts import account_payload, verify_password
from rcm.platform.errors import ApiError
from rcm.platform.identity import User, require_owner, require_role
from rcm.platform.workspaces.models import WorkspaceOwner
from rcm.platform.workspaces.service import protect_owner  # noqa: F401 (compatibility export)


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: str = Field(max_length=64)
    password: str = Field(min_length=1, max_length=256)
    mfa_code: str | None = Field(default=None, max_length=32)


class Transfer(Confirmation):
    account_id: int = Field(gt=0)


class Assign(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_id: int = Field(gt=0)
    reason: str = Field(min_length=8, max_length=200)


def admin(user: User = Depends(require_role("admin"))) -> User:
    if user.support is not None:
        raise ApiError(403, "workspace_support", "A support session cannot change workspace ownership")
    return user


def reauthenticate(db, request, user, body):
    row = db.scalar(select(UserAccount).where(UserAccount.username == user.user_id,
                                             UserAccount.tenant_id == user.tenant_id, UserAccount.active.is_(True)))
    if body.confirm != user.tenant_id or row is None or not verify_password(body.password, row.password_hash):
        raise ApiError(403, "workspace_confirmation", "Confirm the workspace and your current password")
    if mfa.enabled(row) and (not body.mfa_code or not mfa.verify(row, body.mfa_code,
                                                    secret_value(request.app.state.settings.hash_secret), time.time())):
        raise ApiError(403, "mfa_code", "Enter a valid authenticator code")
    return row


def register_routes(app: FastAPI) -> None:
    @app.get("/v1/workspace")
    def workspace(request: Request, user: User = Depends(require_role("viewer"))):
        with request.app.state.sessions() as db:
            tenant = db.get(Tenant, user.tenant_id)
            owner = db.get(WorkspaceOwner, user.tenant_id)
            account = db.get(UserAccount, owner.account_id) if owner else None
            return {"id": user.tenant_id, "name": tenant.name if tenant else user.tenant_id,
                    "kind": tenant.kind if tenant else "other", "role": "owner" if account and account.username == user.user_id
                    else "admin" if user.role == "admin" else "member",
                    "owner": {"id": account.id, "name": account.display_name} if account else None,
                    "members": db.scalar(select(func.count()).select_from(UserAccount).where(
                        UserAccount.tenant_id == user.tenant_id, UserAccount.active.is_(True))) or 0}

    @app.get("/v1/workspace/members")
    def members(request: Request, user: User = Depends(admin)):
        with request.app.state.sessions() as db:
            owner = db.get(WorkspaceOwner, user.tenant_id)
            rows = db.scalars(select(UserAccount).where(UserAccount.tenant_id == user.tenant_id).order_by(UserAccount.id)).all()
            return {"members": [{**account_payload(row), "workspace_role": "owner" if owner and owner.account_id == row.id
                                  else "admin" if row.role == "admin" else "member"} for row in rows]}

    @app.post("/v1/workspace/claim-ownership")
    def claim(body: Confirmation, request: Request, user: User = Depends(admin)):
        try:
            with request.app.state.sessions.begin() as db:
                # Serialize ownership setup with ordinary team changes on both supported databases.
                db.execute(update(Tenant).where(Tenant.id == user.tenant_id).values(name=Tenant.name))
                row = reauthenticate(db, request, user, body)
                count = db.scalar(select(func.count()).select_from(UserAccount).where(
                    UserAccount.tenant_id == user.tenant_id, UserAccount.role == "admin", UserAccount.active.is_(True)))
                if count != 1 or db.get(WorkspaceOwner, user.tenant_id):
                    raise ApiError(409, "workspace_owner", "Ownership needs the platform operator when several administrators exist")
                db.add(WorkspaceOwner(tenant_id=user.tenant_id, account_id=row.id, assigned_by=user.user_id))
                db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="workspace_owner_claimed",
                                object_type="workspace", object_id=user.tenant_id))
        except IntegrityError:
            raise ApiError(409, "workspace_owner", "Workspace ownership is already assigned") from None
        return {"assigned": True}

    @app.post("/v1/workspace/transfer")
    def transfer(body: Transfer, request: Request, user: User = Depends(admin)):
        with request.app.state.sessions.begin() as db:
            db.execute(update(Tenant).where(Tenant.id == user.tenant_id).values(name=Tenant.name))
            actor = reauthenticate(db, request, user, body)
            owner = db.get(WorkspaceOwner, user.tenant_id)
            target = db.get(UserAccount, body.account_id)
            if owner is None or owner.account_id != actor.id:
                raise ApiError(403, "workspace_owner", "Only the workspace owner can transfer ownership")
            if target is None or target.tenant_id != user.tenant_id or not target.active or target.role != "admin":
                raise ApiError(422, "workspace_target", "Choose an active administrator in this workspace")
            owner.account_id, owner.assigned_by, owner.assigned_at = target.id, user.user_id, datetime.now(UTC)
            db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="workspace_owner_transferred",
                            object_type="workspace", object_id=user.tenant_id, detail={"account_id": target.id}))
        return {"transferred": True}

    @app.put("/v1/owner/tenants/{tenant_id}/workspace-owner")
    def assign(tenant_id: str, body: Assign, request: Request, user: User = Depends(require_owner)):
        with request.app.state.sessions.begin() as db:
            target = db.get(UserAccount, body.account_id)
            if target is None or target.tenant_id != tenant_id or not target.active or target.role != "admin":
                raise ApiError(422, "workspace_target", "Choose an active administrator in this workspace")
            db.execute(update(Tenant).where(Tenant.id == tenant_id).values(name=Tenant.name))
            owner = db.get(WorkspaceOwner, tenant_id)
            if owner is None:
                owner = WorkspaceOwner(tenant_id=tenant_id, account_id=target.id, assigned_by=user.user_id)
                db.add(owner)
            owner.account_id, owner.assigned_by, owner.assigned_at = target.id, user.user_id, datetime.now(UTC)
            db.add(AuditLog(tenant_id=tenant_id, user_id=user.user_id, action="workspace_owner_assigned",
                            object_type="workspace", object_id=tenant_id, detail={"account_id": target.id, "reason": body.reason}))
        return {"assigned": True}
