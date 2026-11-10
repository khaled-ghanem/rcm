"""Staying signed in, trusted browsers and the MFA switch (rcm.api.grants; docs/SECURITY.md, "Sessions")."""

import time
from datetime import UTC, datetime, timedelta

import pytest

from rcm.admin import mfa
from rcm.api import grants
from rcm.config import Settings
from rcm.config.settings import secret_value
from rcm.db.models import AuditLog, AuthGrant, Tenant, UserAccount
from rcm.platform.accounts import create_account, hash_password
from rcm.platform.identity import create_token

PASSWORD = "correct horse battery"


@pytest.fixture()
def people(client):
    with client.app.state.sessions() as db:
        db.add(Tenant(id="h1", name="Al Noor Hospital", config_json={}))
        for name, role in (("sara.admin", "admin"), ("ali.admin", "admin"), ("nurse.ops", "operator")):
            create_account(db, tenant_id="h1", username=name, password=PASSWORD, role=role, created_by="test")
        db.commit()
    return client


def login(client, username, console="app"):
    return client.post("/v1/auth/login", json={"username": username, "password": PASSWORD, "console": console})


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def code(secret: str, ahead: int = 0) -> str:
    return mfa.code_at(secret, int(time.time() // mfa.STEP) + ahead)


def account(client, username) -> UserAccount:
    with client.app.state.sessions() as db:
        return db.query(UserAccount).filter_by(username=username).one()


def test_a_session_is_renewed_from_the_refresh_cookie_without_the_password(people):
    first = login(people, "nurse.ops")
    assert first.status_code == 200 and first.json()["access_token"]
    cookie = first.headers["set-cookie"]
    assert "tq_refresh=" in cookie and "HttpOnly" in cookie and "Path=/v1/auth" in cookie and "samesite=lax" in cookie.lower()
    old = people.cookies.get("tq_refresh")
    again = people.post("/v1/auth/refresh")  # no bearer: the cookie alone
    assert again.status_code == 200, again.text
    session = again.json()
    assert people.get("/v1/me", headers=bearer(session["access_token"])).json()["user"] == "nurse.ops"
    assert people.cookies.get("tq_refresh") != old  # replaced on every use
    with people.app.state.sessions() as db:
        grant = db.query(AuthGrant).filter_by(kind="refresh").one()
        assert old not in (grant.token_hash, grant.prev_hash)  # only HMACs are kept


def test_a_replaced_token_works_only_for_a_moment_then_ends_the_grant(people):
    login(people, "nurse.ops")
    old = people.cookies.get("tq_refresh")
    assert people.post("/v1/auth/refresh").status_code == 200
    people.cookies.clear()
    people.cookies.set("tq_refresh", old)
    assert people.post("/v1/auth/refresh").status_code == 200  # another tab, a second later
    with people.app.state.sessions() as db:
        grant = db.query(AuthGrant).filter_by(kind="refresh").one()
        grant.rotated_at = datetime.now(UTC) - timedelta(seconds=grants.ROTATION_GRACE + 5)
        db.commit()
    stolen = people.post("/v1/auth/refresh")
    assert stolen.status_code == 401 and stolen.json()["error"]["code"] == "session_ended"
    with people.app.state.sessions() as db:
        assert db.query(AuthGrant).filter_by(kind="refresh").one().revoked_at is not None  # copied: the grant ends


def test_signing_out_a_new_password_or_a_closed_account_end_it(people):
    login(people, "nurse.ops")
    assert people.post("/v1/auth/logout").status_code == 204
    assert people.post("/v1/auth/refresh").status_code == 401
    login(people, "nurse.ops")
    with people.app.state.sessions() as db:
        db.query(UserAccount).filter_by(username="nurse.ops").one().password_hash = hash_password("a brand new password")
        db.commit()
    assert people.post("/v1/auth/refresh").status_code == 401
    with people.app.state.sessions() as db:
        db.query(UserAccount).filter_by(username="nurse.ops").one().password_hash = hash_password(PASSWORD)
        db.commit()
    login(people, "nurse.ops")
    with people.app.state.sessions() as db:
        db.query(UserAccount).filter_by(username="nurse.ops").one().active = False
        db.commit()
    assert people.post("/v1/auth/refresh").status_code == 401


def test_signing_out_everywhere_ends_every_browser(people):
    token = login(people, "nurse.ops").json()["access_token"]
    other = people.cookies.get("tq_refresh")
    login(people, "nurse.ops")  # a second browser (the first one's grant is replaced in this jar)
    assert people.delete("/v1/me/sessions", headers=bearer(token)).json()["ended"] >= 1
    assert people.post("/v1/auth/refresh").status_code == 401
    people.cookies.clear()
    people.cookies.set("tq_refresh", other)
    assert people.post("/v1/auth/refresh").status_code == 401


def test_the_refresh_keeps_the_console_and_follows_the_current_role(people):
    login(people, "ali.admin", console="admin")
    assert people.post("/v1/auth/refresh").json()["console"] == "admin"
    with people.app.state.sessions() as db:
        db.query(UserAccount).filter_by(username="ali.admin").one().role = "operator"
        db.commit()
    renewed = people.post("/v1/auth/refresh").json()
    assert renewed["role"] == "operator" and renewed["console"] == "app"  # no admin console without the role


def test_a_demo_sign_in_drops_a_refresh_cookie_left_behind(people, monkeypatch):
    login(people, "nurse.ops")
    monkeypatch.setattr(people.app.state.settings, "demo_tenant", "sandbox")
    admin = bearer(create_token(secret_value(people.app.state.settings.jwt_secret), "sara.admin", "h1", "admin", console="admin"))
    key = people.post("/v1/admin/demo-invites", json={"name": "Visitor", "organization": "X"}, headers=admin)
    assert key.status_code == 201, key.text
    demo = people.post("/v1/auth/demo", json={"key": key.json()["key"]})
    assert demo.status_code == 200 and people.cookies.get("tq_refresh") is None
    assert people.post("/v1/auth/refresh").status_code == 401  # never someone else's session


# ---- trusted browsers -------------------------------------------------------------------------------------------------

@pytest.fixture()
def enrolled(people, monkeypatch):
    """sara.admin with two-step sign-in on (set up at her first sign-in, required of admins)."""
    monkeypatch.setattr(people.app.state.settings, "mfa_required", True)
    first = login(people, "sara.admin").json()
    setup = people.post("/v1/auth/mfa/setup", json={"mfa_token": first["mfa_token"]}).json()
    done = people.post("/v1/auth/mfa/activate", json={"mfa_token": first["mfa_token"], "code": code(setup["secret"])})
    assert done.status_code == 200
    assert not any(k.startswith("tq_dev_") for k in people.cookies.keys())  # not trusted unless asked
    return setup["secret"]


def verify(client, secret, remember, ahead=1):
    ticket = login(client, "sara.admin").json()
    assert ticket["mfa"] == "verify", ticket
    res = client.post("/v1/auth/mfa", json={"mfa_token": ticket["mfa_token"], "code": code(secret, ahead), "remember": remember})
    assert res.status_code == 200, res.text
    return res


def test_a_trusted_browser_skips_the_code_until_the_second_step_is_reset(people, enrolled):
    verify(people, enrolled, remember=True)
    cookie = grants.device_cookie("sara.admin")
    assert people.cookies.get(cookie)
    straight = login(people, "sara.admin")
    assert straight.status_code == 200 and straight.json()["access_token"] and "mfa" not in straight.json()
    with people.app.state.sessions() as db:
        last = db.query(AuditLog).filter_by(action="signed_in_app").order_by(AuditLog.id.desc()).first()
        assert last.detail == {"mfa": "trusted_browser"}
    other = bearer(create_token(secret_value(people.app.state.settings.jwt_secret), "ali.admin", "h1", "admin", console="admin"))
    sara = account(people, "sara.admin")
    assert people.post(f"/v1/admin/users/{sara.id}/mfa/reset", headers=other).status_code == 200
    assert login(people, "sara.admin").json()["mfa"] == "enroll"  # a reset second step ends the trust


def test_trust_is_per_account_and_can_be_forgotten(people, enrolled):
    session = verify(people, enrolled, remember=True).json()
    trusted = people.cookies.get(grants.device_cookie("sara.admin"))
    # a cookie made for one account opens nothing for another, even under that account's name
    with people.app.state.sessions() as db:
        other = db.query(UserAccount).filter_by(username="ali.admin").one()
        other.mfa_secret = mfa.seal(mfa.new_secret(), secret_value(people.app.state.settings.hash_secret))
        db.commit()
    people.cookies.set(grants.device_cookie("ali.admin"), trusted)
    assert login(people, "ali.admin").json()["mfa"] == "verify"
    me = people.get("/v1/me/mfa", headers=bearer(session["access_token"])).json()
    assert me["trusted_browsers"] == 1 and me["trusted_days"] == 30
    forgot = people.delete("/v1/me/trusted-browsers", headers=bearer(session["access_token"]))
    assert forgot.status_code == 200 and forgot.json()["ended"] == 1 and forgot.json()["trusted_browsers"] == 0
    people.cookies.set(grants.device_cookie("sara.admin"), trusted)  # even if the browser kept the cookie
    assert login(people, "sara.admin").json()["mfa"] == "verify"


def test_a_code_without_remember_does_not_trust_the_browser(people, enrolled):
    verify(people, enrolled, remember=False)
    assert login(people, "sara.admin").json()["mfa"] == "verify"


# ---- who must use it ----------------------------------------------------------------------------------------------------

def test_the_switch_is_on_in_prod_only_unless_require_mfa_says(monkeypatch):
    assert Settings(_env_file=None).mfa_required is False
    prod = {"env": "prod", "jwt_secret": "j" * 32, "hash_secret": "h" * 32}
    assert Settings(_env_file=None, **prod).mfa_required is True
    monkeypatch.setenv("REQUIRE_MFA", "false")
    assert Settings(_env_file=None, **prod).mfa_required is False
    monkeypatch.delenv("REQUIRE_MFA")
    monkeypatch.setenv("RCM_MFA_REQUIRED", "1")
    assert Settings(_env_file=None).mfa_required is True


def test_without_the_switch_an_admin_signs_in_with_the_password_alone(people):
    res = login(people, "sara.admin", console="admin")
    assert res.status_code == 200 and res.json()["access_token"] and res.json()["console"] == "admin"


def test_the_owner_may_make_it_optional_for_one_organization(people, monkeypatch):
    monkeypatch.setattr(people.app.state.settings, "mfa_required", True)
    monkeypatch.setattr(people.app.state.settings, "platform_tenant", "teriaq")
    owner = bearer(create_token(secret_value(people.app.state.settings.jwt_secret), "khaled", "teriaq", "admin", console="admin"))
    hospital_admin = bearer(create_token(secret_value(people.app.state.settings.jwt_secret), "sara.admin", "h1", "admin", console="admin"))
    assert people.put("/v1/admin/settings/mfa", json={"policy": "optional"}, headers=hospital_admin).status_code == 422
    assert login(people, "sara.admin").json()["mfa"] == "enroll"
    assert people.put("/v1/owner/tenants/h1/mfa", json={"policy": "optional"}, headers=owner).status_code == 200
    assert login(people, "sara.admin").json()["access_token"]
    assert people.put("/v1/owner/tenants/h1/mfa", json={"policy": "optional"}, headers=hospital_admin).status_code == 403


def test_a_new_requirement_ends_a_refresh_grant_until_the_person_sets_it_up(people, monkeypatch):
    login(people, "nurse.ops")
    with people.app.state.sessions() as db:
        db.get(Tenant, "h1").config_json = {"security": {"mfa": "all"}}
        db.commit()
    monkeypatch.setattr(people.app.state.settings, "mfa_required", True)
    assert people.post("/v1/auth/refresh").status_code == 401
    assert login(people, "nurse.ops").json()["mfa"] == "enroll"


def test_answers_carry_the_security_headers(client):
    res = client.get("/healthz")
    for name in ("X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy", "Content-Security-Policy"):
        assert res.headers.get(name), name
    assert res.headers["X-Frame-Options"] == "DENY" and "Strict-Transport-Security" not in res.headers
