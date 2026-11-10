from datetime import UTC, datetime, timedelta

import pytest

from rcm.config.settings import secret_value
from rcm.db.models import DemoInvite, UserAccount
from rcm.platform.accounts import bootstrap_admin, create_account, hash_password, verify_password
from rcm.platform.identity import create_token

PASSWORD = "correct horse battery"


@pytest.fixture()
def accounts(client):
    with client.app.state.sessions() as db:
        create_account(db, tenant_id="demo", username="Khaled", password=PASSWORD, role="admin", created_by="test",
                       display_name="Khaled G")
        create_account(db, tenant_id="demo", username="nurse.ops", password=PASSWORD, role="operator", created_by="test")
        db.commit()
    return client


def login(client, username, password=PASSWORD, console="app"):
    return client.post("/v1/auth/login", json={"username": username, "password": password, "console": console})


def bearer(res):
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_passwords_are_hashed_with_a_salt():
    one, two = hash_password(PASSWORD), hash_password(PASSWORD)
    assert one != two and PASSWORD not in one and one.startswith("scrypt$")
    assert verify_password(PASSWORD, one) and not verify_password("wrong password!", one)
    assert not verify_password(PASSWORD, "garbage")


def test_people_sign_in_with_their_name_and_password(accounts):
    res = login(accounts, "  KHALED ", console="app")
    assert res.status_code == 200, res.text
    assert res.json()["console"] == "app" and res.json()["expires_in"] == 720 * 60
    me = accounts.get("/v1/me", headers=bearer(res)).json()
    assert me["user"] == "khaled" and me["name"] == "Khaled G" and me["role"] == "admin" and me["console"] == "app"
    assert me["tenant_id"] == "demo" and "recovery" in me["products"]
    for wrong in (login(accounts, "khaled", "not the password"), login(accounts, "nobody-here")):
        assert wrong.status_code == 401 and wrong.json()["error"]["code"] == "invalid_credentials"
    with accounts.app.state.sessions() as db:
        row = db.query(UserAccount).filter_by(username="khaled").one()
        assert row.last_login_at is not None and PASSWORD not in row.password_hash


def test_the_admin_console_is_its_own_door(accounts):
    refused = login(accounts, "nurse.ops", console="admin")
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "not_admin"
    admin = login(accounts, "khaled", console="admin")
    assert accounts.get("/v1/me", headers=bearer(admin)).json()["console"] == "admin"
    # a forged console claim does not make an operator an admin
    forged = create_token(secret_value(accounts.app.state.settings.jwt_secret), "nurse.ops", "demo", "operator", console="admin")
    assert accounts.get("/v1/me", headers={"Authorization": f"Bearer {forged}"}).json()["console"] == "app"


def test_guessing_is_slowed_down_but_signing_in_often_is_not(accounts):
    assert all(login(accounts, "khaled").status_code == 200 for _ in range(12))  # successes never count
    codes = [login(accounts, "nurse.ops", f"guess number {i}").status_code for i in range(9)]
    assert codes[:8] == [401] * 8 and codes[8] == 429
    assert login(accounts, "nurse.ops").status_code == 429  # even the right password waits out the window


def test_admins_manage_the_hospitals_accounts(accounts):
    admin = bearer(login(accounts, "khaled", console="admin"))
    made = accounts.post("/v1/admin/users", headers=admin,
                         json={"username": "coder1", "display_name": "Coder One", "role": "viewer", "password": PASSWORD})
    assert made.status_code == 201, made.text
    assert made.json()["role"] == "viewer" and "password_hash" not in made.json()
    taken = accounts.post("/v1/admin/users", headers=admin, json={"username": "coder1", "password": PASSWORD})
    assert taken.status_code == 422 and taken.json()["error"]["code"] == "invalid_account"
    short = accounts.post("/v1/admin/users", headers=admin, json={"username": "coder2", "password": "short"})
    assert short.status_code == 422
    names = [u["username"] for u in accounts.get("/v1/admin/users", headers=admin).json()["users"]]
    assert set(names) == {"khaled", "nurse.ops", "coder1"}
    me_id = next(u["id"] for u in accounts.get("/v1/admin/users", headers=admin).json()["users"] if u["username"] == "khaled")
    last = accounts.put(f"/v1/admin/users/{me_id}", headers=admin, json={"role": "operator"})
    assert last.status_code == 409 and last.json()["error"]["code"] == "last_admin"
    coder = made.json()["id"]
    off = accounts.put(f"/v1/admin/users/{coder}", headers=admin, json={"active": False})
    assert off.status_code == 200 and off.json()["active"] is False
    assert login(accounts, "coder1").status_code == 401  # a switched-off account cannot sign in
    operator = bearer(login(accounts, "nurse.ops"))
    assert accounts.get("/v1/admin/users", headers=operator).status_code == 403
    other = create_token(secret_value(accounts.app.state.settings.jwt_secret), "x", "other", "admin")
    assert accounts.get("/v1/admin/users", headers={"Authorization": f"Bearer {other}"}).json()["users"] == []


def test_a_demo_key_from_the_admin_opens_the_demo_until_it_expires(accounts, monkeypatch):
    admin = bearer(login(accounts, "khaled", console="admin"))
    invite = {"name": "Dr. Sara", "organization": "Doha Clinic", "email": "sara@example.com", "days": 3}
    assert accounts.post("/v1/admin/demo-invites", json=invite, headers=admin).json()["error"]["code"] == "no_demo"
    assert accounts.get("/v1/auth/options").json() == {"demo": False}
    monkeypatch.setattr(accounts.app.state.settings, "demo_tenant", "sandbox")
    assert accounts.get("/v1/auth/options").json() == {"demo": True}
    made = accounts.post("/v1/admin/demo-invites", json=invite, headers=admin)
    assert made.status_code == 201, made.text
    key = made.json()["key"]
    assert key.startswith("tq_demo_") and made.json()["state"] == "active"

    res = accounts.post("/v1/auth/demo", json={"key": f" {key} "})
    assert res.status_code == 200, res.text
    assert res.json()["expires_in"] == 720 * 60  # a 3-day key still gets one shift at most
    me = accounts.get("/v1/me", headers=bearer(res)).json()
    assert me["tenant_id"] == "sandbox" and me["role"] == "operator" and me["console"] == "app" and me["name"] == "Dr. Sara"
    listed = accounts.get("/v1/admin/demo-invites", headers=admin).json()["invites"]
    assert listed[0]["uses"] == 1 and "key" not in listed[0] and listed[0]["prefix"] == key[:12]

    assert accounts.post("/v1/auth/demo", json={"key": "tq_demo_wrongwrong"}).json()["error"]["code"] == "invalid_demo_key"
    with accounts.app.state.sessions() as db:  # the key runs out: one more hour, then expired
        row = db.get(DemoInvite, listed[0]["id"])
        row.expires_at = datetime.now(UTC) + timedelta(hours=1)
        db.commit()
    assert accounts.post("/v1/auth/demo", json={"key": key}).json()["expires_in"] <= 60 * 60
    with accounts.app.state.sessions() as db:
        db.get(DemoInvite, listed[0]["id"]).expires_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()
    assert accounts.post("/v1/auth/demo", json={"key": key}).json()["error"]["code"] == "demo_key_expired"


def test_a_revoked_demo_key_stops_and_only_admins_make_keys(accounts, monkeypatch):
    monkeypatch.setattr(accounts.app.state.settings, "demo_tenant", "sandbox")
    admin = bearer(login(accounts, "khaled", console="admin"))
    assert accounts.post("/v1/admin/demo-invites", json={"name": "x"},
                         headers=bearer(login(accounts, "nurse.ops"))).status_code == 403
    made = accounts.post("/v1/admin/demo-invites", json={"name": "Prospect"}, headers=admin).json()
    assert accounts.delete(f"/v1/admin/demo-invites/{made['id']}", headers=admin).status_code == 204
    assert accounts.post("/v1/auth/demo", json={"key": made["key"]}).json()["error"]["code"] == "invalid_demo_key"
    assert accounts.get("/v1/admin/demo-invites", headers=admin).json()["invites"][0]["state"] == "revoked"


def test_the_public_site_settings_come_from_the_environment(client, monkeypatch):
    closed = {"open": False, "currency": "USD", "slot_minutes": 30, "paypal_client_id": None, "card": None}
    empty = {"linkedin_url": None, "contact_email": None, "support_email": None, "whatsapp": None, "booking_fee_usd": None,
             "booking": closed}
    assert client.get("/v1/site").json() == empty
    monkeypatch.setattr(client.app.state.settings, "site_linkedin_url", "javascript:alert(1)")
    assert client.get("/v1/site").json() == empty  # only a web address is ever linked
    for name, value in {"site_linkedin_url": "https://www.linkedin.com/company/teriaq", "booking_fee_usd": 50.0,
                        "contact_email": "hello@teriaq.example", "site_whatsapp": "+20 101 468 9818"}.items():
        monkeypatch.setattr(client.app.state.settings, name, value)
    assert client.get("/v1/site").json() == {"linkedin_url": "https://www.linkedin.com/company/teriaq",
                                             "contact_email": "hello@teriaq.example", "support_email": "hello@teriaq.example",
                                             "whatsapp": "201014689818",  # the digits wa.me takes
                                             "booking_fee_usd": 50.0, "booking": closed}  # no calendar: booking closed
    monkeypatch.setattr(client.app.state.settings, "site_whatsapp", "call us")
    assert client.get("/v1/site").json()["whatsapp"] is None  # not a number: no button
    monkeypatch.setattr(client.app.state.settings, "support_email", "support@teriaq.example")
    assert client.get("/v1/site").json()["support_email"] == "support@teriaq.example"
    assert client.get("/v1/booking/slots").json()["error"]["code"] == "booking_closed"


def test_the_first_admin_comes_from_the_environment_once(client):
    sessions = client.app.state.sessions
    assert bootstrap_admin(sessions, "owner", PASSWORD, "demo") is True
    assert bootstrap_admin(sessions, "owner", "another password!", "demo") is False  # never overwritten
    assert bootstrap_admin(sessions, "", "", "demo") is False
    assert login(client, "owner", console="admin").status_code == 200
