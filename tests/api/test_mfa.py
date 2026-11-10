"""Two-step sign-in through the API (rcm.api.mfa_routes; docs/SECURITY.md, "Two-step sign-in")."""

import time

import pytest

from rcm.admin import mfa
from rcm.config.settings import secret_value
from rcm.db.models import AuditLog, Tenant, UserAccount
from rcm.platform.accounts import create_account
from rcm.platform.identity import create_token

PASSWORD = "correct horse battery"


@pytest.fixture()
def people(client, monkeypatch):
    monkeypatch.setattr(client.app.state.settings, "mfa_required", True)
    with client.app.state.sessions() as db:
        db.add(Tenant(id="h1", name="Al Noor Hospital", config_json={}))
        for name, role in (("sara.admin", "admin"), ("ali.admin", "admin"), ("nurse.ops", "operator")):
            create_account(db, tenant_id="h1", username=name, password=PASSWORD, role=role, created_by="test")
        db.commit()
    return client


def login(client, username, console="app", password=PASSWORD):
    return client.post("/v1/auth/login", json={"username": username, "password": password, "console": console})


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def now_code(secret: str, ahead: int = 0) -> str:
    return mfa.code_at(secret, int(time.time() // mfa.STEP) + ahead)


def enrol(client, username, console="app") -> tuple[str, list[str], dict]:
    """Sign in for the first time as someone who must set it up: the secret, the recovery codes and the session."""
    first = login(client, username, console).json()
    assert first["mfa"] == "enroll", first
    setup = client.post("/v1/auth/mfa/setup", json={"mfa_token": first["mfa_token"]}).json()
    done = client.post("/v1/auth/mfa/activate", json={"mfa_token": first["mfa_token"], "code": now_code(setup["secret"])})
    assert done.status_code == 200, done.text
    return setup["secret"], done.json()["recovery_codes"], done.json()["session"]


def test_an_admin_sets_it_up_at_the_first_sign_in_and_the_ticket_is_never_a_session(people):
    first = login(people, "sara.admin", "admin")
    body = first.json()
    assert first.status_code == 200 and body["mfa"] == "enroll" and "access_token" not in body
    assert people.get("/v1/me", headers=bearer(body["mfa_token"])).status_code == 401  # a ticket opens nothing
    setup = people.post("/v1/auth/mfa/setup", json={"mfa_token": body["mfa_token"]}).json()
    assert setup["uri"].startswith("otpauth://totp/Teriaq:sara.admin?secret=") and setup["qr"].startswith("data:image/svg+xml")
    wrong = people.post("/v1/auth/mfa/activate", json={"mfa_token": body["mfa_token"], "code": "000000"})
    assert wrong.status_code == 401 and wrong.json()["error"]["code"] == "invalid_code"
    done = people.post("/v1/auth/mfa/activate", json={"mfa_token": body["mfa_token"], "code": now_code(setup["secret"])})
    assert done.status_code == 200 and len(done.json()["recovery_codes"]) == 10
    session = done.json()["session"]
    me = people.get("/v1/me", headers=bearer(session["access_token"])).json()
    assert me["console"] == "admin" and me["mfa"] == {"enabled": True, "required": True}
    with people.app.state.sessions() as db:
        row = db.query(UserAccount).filter_by(username="sara.admin").one()
        assert row.mfa_secret and setup["secret"] not in row.mfa_secret and row.mfa_pending is None
        actions = [a.action for a in db.query(AuditLog).filter_by(tenant_id="h1")]
        assert "mfa_enabled" in actions and "signed_in_admin" in actions


def test_signing_in_asks_for_a_fresh_code_or_a_recovery_code(people):
    secret, codes, _ = enrol(people, "sara.admin")
    ticket = login(people, "sara.admin").json()
    assert ticket["mfa"] == "verify"
    used = people.post("/v1/auth/mfa", json={"mfa_token": ticket["mfa_token"], "code": now_code(secret)})
    assert used.status_code == 401  # the code the set-up used is spent
    ok = people.post("/v1/auth/mfa", json={"mfa_token": ticket["mfa_token"], "code": now_code(secret, ahead=1)})
    assert ok.status_code == 200 and ok.json()["mfa_used"] == "otp" and ok.json()["access_token"]
    ticket = login(people, "sara.admin").json()
    by_code = people.post("/v1/auth/mfa", json={"mfa_token": ticket["mfa_token"], "code": codes[0]})
    assert by_code.status_code == 200 and by_code.json()["mfa_used"] == "recovery" and by_code.json()["recovery_left"] == 9
    again = people.post("/v1/auth/mfa", json={"mfa_token": ticket["mfa_token"], "code": codes[0]})
    assert again.status_code == 401  # a recovery code works once


def test_wrong_codes_are_limited_and_a_new_password_ends_the_ticket(people):
    enrol(people, "sara.admin")
    ticket = login(people, "sara.admin").json()["mfa_token"]
    codes = [people.post("/v1/auth/mfa", json={"mfa_token": ticket, "code": f"{i:06d}"}).status_code for i in range(6)]
    assert codes[:5] == [401] * 5 and codes[5] == 429
    admin = create_token(secret_value(people.app.state.settings.jwt_secret), "ali.admin", "h1", "admin", console="admin")
    with people.app.state.sessions() as db:
        sara = db.query(UserAccount).filter_by(username="sara.admin").one()
    people.put(f"/v1/admin/users/{sara.id}", headers=bearer(admin), json={"password": "a brand new passphrase"})
    stale = people.post("/v1/auth/mfa", json={"mfa_token": ticket, "code": "123456"})
    assert stale.status_code == 401 and stale.json()["error"]["code"] == "mfa_ticket"


def test_staff_need_it_only_when_the_hospital_requires_it_of_everyone(people):
    assert "access_token" in login(people, "nurse.ops").json()  # one step: not an admin
    admin = bearer(enrol(people, "sara.admin", "admin")[2]["access_token"])
    settings = people.get("/v1/admin/settings", headers=admin).json()["mfa"]
    assert settings == {"policy": "admins", "people": 3, "enabled": 1, "missing": 1}  # ali.admin has not set it up
    changed = people.put("/v1/admin/settings/mfa", headers=admin, json={"policy": "all"})
    assert changed.status_code == 200 and changed.json()["mfa"]["missing"] == 2
    assert login(people, "nurse.ops").json()["mfa"] == "enroll"


def test_people_manage_their_own_and_cannot_switch_off_what_is_required(people, monkeypatch):
    with people.app.state.sessions() as db:
        nurse_id = db.query(UserAccount).filter_by(username="nurse.ops").one().id
    session = bearer(login(people, "nurse.ops").json()["access_token"])
    assert people.get("/v1/me/mfa", headers=session).json()["enabled"] is False
    secret = people.post("/v1/me/mfa/setup", headers=session).json()["secret"]
    codes = people.post("/v1/me/mfa/activate", headers=session, json={"code": now_code(secret)}).json()["recovery_codes"]
    assert len(codes) == 10
    assert people.post("/v1/me/mfa/setup", headers=session).status_code == 409  # on already: turn it off first
    fresh = people.post("/v1/me/mfa/recovery-codes", headers=session, json={"code": now_code(secret, ahead=1)})
    assert fresh.status_code == 200 and set(fresh.json()["recovery_codes"]).isdisjoint(codes)
    off = people.post("/v1/me/mfa/disable", headers=session, json={"code": codes[0]})
    assert off.status_code == 401  # switching it off needs the phone, not a recovery code
    with people.app.state.sessions() as db:  # a minute later, the app's next code (the last one was spent)
        step = db.get(UserAccount, nurse_id).mfa_last_step
    later = time.time() + 60
    monkeypatch.setattr("rcm.api.mfa_routes.time.time", lambda: later)
    off = people.post("/v1/me/mfa/disable", headers=session, json={"code": mfa.code_at(secret, int(later // mfa.STEP))})
    assert int(later // mfa.STEP) > step
    assert off.status_code == 200 and off.json()["enabled"] is False
    monkeypatch.undo()  # back to the real clock (and the switch, set again below)
    monkeypatch.setattr(people.app.state.settings, "mfa_required", True)
    admin = bearer(enrol(people, "sara.admin")[2]["access_token"])
    refused = people.post("/v1/me/mfa/disable", headers=admin, json={"code": "123456"})
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "mfa_required"
    demo = bearer(create_token(secret_value(people.app.state.settings.jwt_secret), "demo:abc", "h1", "operator"))
    assert people.get("/v1/me/mfa", headers=demo).json()["error"]["code"] == "no_account"


def test_a_lost_phone_is_reset_by_another_admin_or_the_owner_never_by_support(people, monkeypatch):
    monkeypatch.setattr(people.app.state.settings, "platform_tenant", "teriaq")
    enrol(people, "sara.admin")
    ali = bearer(enrol(people, "ali.admin", "admin")[2]["access_token"])
    with people.app.state.sessions() as db:
        ids = {r.username: r.id for r in db.query(UserAccount).filter_by(tenant_id="h1")}
    own = people.post(f"/v1/admin/users/{ids['ali.admin']}/mfa/reset", headers=ali)
    assert own.status_code == 409 and own.json()["error"]["code"] == "mfa_self"
    reset = people.post(f"/v1/admin/users/{ids['sara.admin']}/mfa/reset", headers=ali)
    assert reset.status_code == 200 and reset.json()["mfa"] is False
    assert login(people, "sara.admin").json()["mfa"] == "enroll"  # she sets it up again
    owner = bearer(create_token(secret_value(people.app.state.settings.jwt_secret), "khaled", "teriaq", "admin", console="admin"))
    detail = people.get("/v1/owner/tenants/h1", headers=owner).json()
    assert {a["username"]: a["mfa"] for a in detail["admins"]} == {"sara.admin": False, "ali.admin": True}
    by_owner = people.post(f"/v1/owner/tenants/h1/users/{ids['ali.admin']}/mfa/reset", headers=owner)
    assert by_owner.status_code == 200
    with people.app.state.sessions() as db:
        who = [(a.user_id, a.action) for a in db.query(AuditLog).filter_by(action="mfa_reset")]
    assert ("ali.admin", "mfa_reset") in who and ("teriaq:khaled", "mfa_reset") in who
    helper = bearer(create_token(secret_value(people.app.state.settings.jwt_secret), "teriaq support", "h1", "admin",
                                 console="admin", support=1))
    for method, path, body in (("post", f"/v1/admin/users/{ids['nurse.ops']}/mfa/reset", None),
                               ("put", "/v1/admin/settings/mfa", {"policy": "all"}), ("get", "/v1/me/mfa", None)):
        res = getattr(people, method)(path, headers=helper, **({"json": body} if body else {}))
        assert res.status_code in (401, 403), (path, res.status_code)


def test_the_command_line_resets_the_owners_own(people, settings, monkeypatch):
    from rcm.platform import accounts

    enrol(people, "sara.admin")
    monkeypatch.setattr("rcm.config.get_settings", lambda: settings)
    assert accounts.main(["mfa-reset", "--username", "sara.admin"]) == 0
    assert login(people, "sara.admin").json()["mfa"] == "enroll"
    assert accounts.main(["mfa-reset", "--username", "nobody.here"]) == 2
