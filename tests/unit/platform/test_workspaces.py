"""Ownership is distinct from service permissions and cannot cross tenant or support-session boundaries."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from rcm.api.accounts import hash_password
from rcm.api.errors import ApiError
from rcm.api.grants import password_print
from rcm.api.security import create_token
from rcm.config.settings import secret_value
from rcm.db.models import AuditLog, Tenant, UserAccount
from rcm.platform.http import install_http
from rcm.platform.workspaces.models import WorkspaceOwner
from rcm.platform.workspaces.routes import protect_owner, register_routes


@pytest.fixture()
def workspace(sessions, platform_settings):
    with sessions.begin() as db:
        db.add_all([Tenant(id="hospital", name="Hospital"), Tenant(id="other", name="Other")])
        for name, tenant, role in (("first", "hospital", "admin"), ("second", "hospital", "operator"),
                                   ("outsider", "other", "admin")):
            db.add(UserAccount(tenant_id=tenant, username=name, display_name=name, role=role,
                               password_hash=hash_password("Synthetic-Owner-Password123"), created_by="test"))
    app = FastAPI()
    app.state.sessions, app.state.settings = sessions, platform_settings
    from rcm.api.auth_routes import register_auth_routes
    from rcm.api.mfa_routes import register_mfa_routes

    register_routes(app)
    register_auth_routes(app)
    register_mfa_routes(app)
    install_http(app)
    with TestClient(app) as client:
        yield client


def auth(client, name, *, support=None):
    with client.app.state.sessions() as db:
        row = db.scalar(select(UserAccount).where(UserAccount.username == name))
        return {"Authorization": "Bearer " + create_token(secret_value(client.app.state.settings.jwt_secret), row.username,
            row.tenant_id, row.role, console="app", support=support, session_stamp=password_print(row))}


def confirmation():
    return {"confirm": "hospital", "password": "Synthetic-Owner-Password123"}


def test_sole_admin_can_claim_and_must_transfer_before_demotion(workspace, sessions):
    result = workspace.post("/v1/workspace/claim-ownership", json=confirmation(), headers=auth(workspace, "first"))
    assert result.status_code == 200
    info = workspace.get("/v1/workspace", headers=auth(workspace, "first")).json()
    assert info["role"] == "owner" and info["members"] == 2
    with sessions() as db:
        owner = db.scalar(select(UserAccount).where(UserAccount.username == "first"))
        with pytest.raises(ApiError) as exc:
            protect_owner(db, owner, "operator", None)
        assert exc.value.detail["code"] == "workspace_owner"
        assert db.scalar(select(AuditLog).where(AuditLog.action == "workspace_owner_claimed"))


def test_owner_transfer_checks_target_and_takes_effect_immediately(workspace, sessions):
    first = auth(workspace, "first")
    assert workspace.post("/v1/workspace/claim-ownership", json=confirmation(), headers=first).status_code == 200
    with sessions.begin() as db:
        second = db.scalar(select(UserAccount).where(UserAccount.username == "second"))
        second.role = "admin"
        second_id = second.id
        outsider_id = db.scalar(select(UserAccount.id).where(UserAccount.username == "outsider"))
    assert workspace.post("/v1/workspace/transfer", json={**confirmation(), "account_id": outsider_id}, headers=first).status_code == 422
    assert workspace.post("/v1/workspace/transfer", json={**confirmation(), "account_id": second_id}, headers=first).status_code == 200
    assert workspace.get("/v1/workspace", headers=auth(workspace, "second")).json()["role"] == "owner"
    assert workspace.post("/v1/workspace/transfer", json={**confirmation(), "account_id": second_id}, headers=first).status_code == 403
    with sessions() as db:
        assert db.get(WorkspaceOwner, "hospital").account_id == second_id


def test_multiple_admins_cannot_race_to_take_ownership(workspace, sessions):
    with sessions.begin() as db:
        db.scalar(select(UserAccount).where(UserAccount.username == "second")).role = "admin"
    result = workspace.post("/v1/workspace/claim-ownership", json=confirmation(), headers=auth(workspace, "first"))
    assert result.status_code == 409
    with sessions() as db:
        assert db.get(WorkspaceOwner, "hospital") is None


def test_current_role_and_active_flag_revoke_existing_access(workspace, sessions):
    first = auth(workspace, "first")
    assert workspace.get("/v1/workspace/members", headers=first).status_code == 200
    with sessions.begin() as db:
        db.scalar(select(UserAccount).where(UserAccount.username == "first")).role = "operator"
    assert workspace.get("/v1/workspace/members", headers=first).status_code == 401
    token = auth(workspace, "first")
    assert workspace.get("/v1/workspace/members", headers=token).status_code == 403
    with sessions.begin() as db:
        db.scalar(select(UserAccount).where(UserAccount.username == "first")).active = False
    assert workspace.get("/v1/workspace", headers=token).status_code == 401


def test_wrong_password_and_foreign_workspace_are_rejected(workspace):
    first = auth(workspace, "first")
    assert workspace.post("/v1/workspace/claim-ownership", json={**confirmation(), "password": "wrong"}, headers=first).status_code == 403
    assert workspace.post("/v1/workspace/claim-ownership", json=confirmation(), headers=auth(workspace, "outsider")).status_code == 403
    assert workspace.get("/v1/workspace/members", headers=auth(workspace, "second")).status_code == 403


def test_another_admin_cannot_take_ownership_by_resetting_owner_credentials(workspace, sessions):
    first = auth(workspace, "first")
    assert workspace.post("/v1/workspace/claim-ownership", json=confirmation(), headers=first).status_code == 200
    with sessions.begin() as db:
        db.scalar(select(UserAccount).where(UserAccount.username == "second")).role = "admin"
        owner_id = db.scalar(select(UserAccount.id).where(UserAccount.username == "first"))
    second = auth(workspace, "second")
    for body in ({"password": "Attempted-Takeover-Password123"}, {"email": "other-admin@example.test"}):
        response = workspace.put(f"/v1/admin/users/{owner_id}", json=body, headers=second)
        assert response.status_code == 409 and response.json()["error"]["code"] == "workspace_owner_credentials"
    response = workspace.post(f"/v1/admin/users/{owner_id}/mfa/reset", headers=second)
    assert response.status_code == 409 and response.json()["error"]["code"] == "workspace_owner_credentials"
