"""Signing in with the hospital's own accounts, against a fake OpenID provider (rcm.api.sso_routes)."""

import base64
import hashlib
import json
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from rcm.admin import sso
from rcm.config.settings import secret_value
from rcm.db.models import AuditLog, Invitation, Tenant, UserAccount
from rcm.platform.accounts import create_account
from rcm.platform.identity import create_token

PASSWORD = "correct horse battery"
DIRECTORY = "0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5b"
ISSUER = f"https://login.microsoftonline.com/{DIRECTORY}/v2.0"
CLIENT = "teriaq-client-id"


class FakeProvider:
    """An OpenID provider: discovery, keys, and a token endpoint that checks the PKCE verifier."""

    def __init__(self, issuer=ISSUER):
        self.issuer = issuer
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        self.jwks = {"keys": [{**jwk, "kid": "k1", "use": "sig", "alg": "RS256"}]}
        self.challenges: dict[str, str] = {}  # code -> the PKCE challenge it was issued for
        self.claims: dict = {}
        self.down = False

    def issue(self, url: str, **claims) -> str:
        """The provider's side of the sign-in: a code for this authorization request, with the claims to vouch for."""
        query = parse_qs(urlsplit(url).query)
        code = f"code-{len(self.challenges)}"
        self.challenges[code] = query["code_challenge"][0]
        self.claims[code] = {"iss": self.issuer, "aud": CLIENT, "sub": "subject-1", "iat": int(time.time()),
                             "exp": int(time.time()) + 600, "nonce": query["nonce"][0], "tid": DIRECTORY,
                             "email": "sara@noor.example", "name": "Sara K", **claims}
        return code

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            return httpx.Response(503)
        if request.url.path.endswith("/.well-known/openid-configuration"):
            return httpx.Response(200, json={"issuer": self.issuer, "authorization_endpoint": f"{self.issuer}/authorize",
                                             "token_endpoint": f"{self.issuer}/token", "jwks_uri": f"{self.issuer}/keys"})
        if request.url.path.endswith("/keys"):
            return httpx.Response(200, json=self.jwks)
        if request.url.path.endswith("/token"):
            form = parse_qs(request.content.decode())
            code, verifier = form["code"][0], form["code_verifier"][0]
            want = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
            if self.challenges.get(code) != want or form["client_secret"][0] != "s3cret" or form["client_id"][0] != CLIENT:
                return httpx.Response(400, json={"error": "invalid_grant"})
            token = jwt.encode(self.claims[code], self.key, algorithm="RS256", headers={"kid": "k1"})
            return httpx.Response(200, json={"id_token": token, "token_type": "Bearer"})
        return httpx.Response(404)


@pytest.fixture()
def hospital(client):
    sso.clear_caches()
    idp = FakeProvider()
    client.app.state.sso_http = httpx.Client(transport=httpx.MockTransport(idp.handler))
    with client.app.state.sessions() as db:
        db.add(Tenant(id="noor", name="Al Noor Hospital", config_json={}))
        db.add(Tenant(id="other", name="Other Hospital", config_json={}))
        create_account(db, tenant_id="noor", username="noor.admin", password=PASSWORD, role="admin", created_by="t",
                       email="it@noor.example")
        create_account(db, tenant_id="noor", username="noor.nurse", password=PASSWORD, role="operator", created_by="t",
                       email="nurse@noor.example")
        db.commit()
    admin = {"Authorization": "Bearer " + create_token(secret_value(client.app.state.settings.jwt_secret), "noor.admin", "noor", "admin",
                                                         console="admin")}
    yield client, idp, admin
    sso.clear_caches()


def connect(client, admin, **over):
    body = {"provider": "entra", "directory": DIRECTORY, "client_id": CLIENT, "client_secret": "s3cret",
            "domains": ["Noor.example"], "join": "invited", **over}
    return client.put("/v1/admin/sso", headers=admin, json=body)


def sign_in(client, idp, email="sara@noor.example", console="app", typed=None, **claims):
    """Start (with the e-mail typed on the sign-in page), let the provider answer for `email`, come back."""
    start = client.post("/v1/auth/sso/start", json={"email": typed or email, "console": console})
    assert start.status_code == 200, start.text
    url = start.json()["url"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    code = idp.issue(url, email=email, **claims)
    return client.get("/v1/auth/sso/callback", params={"code": code, "state": state}, follow_redirects=False), state, code


def session_of(res) -> str:
    fragment = parse_qs(urlsplit(res.headers["location"]).fragment)
    return fragment["t"][0]


def test_a_hospital_connects_its_provider_and_its_people_sign_in(hospital):
    client, idp, admin = hospital
    made = connect(client, admin)
    assert made.status_code == 200, made.text
    got = client.get("/v1/admin/sso", headers=admin).json()
    assert got["connection"]["domains"] == ["noor.example"] and got["connection"]["has_secret"]
    assert "client_secret" not in got["connection"] and got["redirect_uri"].endswith("/v1/auth/sso/callback")
    with client.app.state.sessions() as db:
        db.add(Invitation(tenant_id="noor", email="sara@noor.example", display_name="", role="operator", prefix="tq_inv_x",
                          token_hash="h" * 64, created_by="noor.admin", expires_at=_later()))
        db.commit()
    start = client.post("/v1/auth/sso/start", json={"email": "Sara@NOOR.example"}).json()
    query = parse_qs(urlsplit(start["url"]).query)
    assert start["url"].startswith(f"{ISSUER}/authorize?") and query["code_challenge_method"] == ["S256"]
    assert query["login_hint"] == ["sara@noor.example"] and "code_verifier" not in start["url"]
    res, _, _ = sign_in(client, idp)
    assert res.status_code == 303 and urlsplit(res.headers["location"]).path == "/sso", res.headers["location"]
    me = client.get("/v1/me", headers={"Authorization": f"Bearer {session_of(res)}"}).json()
    assert me["tenant_id"] == "noor" and me["role"] == "operator"  # the invitation's role
    with client.app.state.sessions() as db:
        row = db.query(UserAccount).filter_by(email="sara@noor.example").one()
        assert row.created_by.startswith("invitation:")
        assert any(a.detail == {"mfa": "sso"} for a in db.query(AuditLog).filter_by(action="signed_in_app"))
    again, _, _ = sign_in(client, idp)  # the second time it is simply her account
    assert urlsplit(again.headers["location"]).path == "/sso"


def test_every_check_of_the_token_holds(hospital):
    client, idp, admin = hospital
    connect(client, admin, join="domain")
    wrong_org, _, _ = sign_in(client, idp, tid="99999999-0000-0000-0000-000000000000")
    assert wrong_org.headers["location"].endswith("/login?sso=sso_wrong_org")
    other_nonce, _, _ = sign_in(client, idp, nonce="not-this-sign-in")
    assert other_nonce.headers["location"].endswith("/login?sso=sso_failed")
    other_audience, _, _ = sign_in(client, idp, aud="someone-else")
    assert other_audience.headers["location"].endswith("/login?sso=sso_failed")
    other_domain, _, _ = sign_in(client, idp, email="x@gmail.com", typed="sara@noor.example")
    assert other_domain.headers["location"].endswith("/login?sso=sso_wrong_org")
    expired, _, _ = sign_in(client, idp, exp=int(time.time()) - 3600)
    assert expired.headers["location"].endswith("/login?sso=sso_failed")
    ok, state, code = sign_in(client, idp, email="new.person@noor.example")
    assert urlsplit(ok.headers["location"]).path == "/sso"  # anyone of the domain joins (the hospital allowed it)
    replay = client.get("/v1/auth/sso/callback", params={"code": code, "state": state}, follow_redirects=False)
    assert replay.headers["location"].endswith("/login?sso=sso_state")  # a state works once
    with client.app.state.sessions() as db:
        made = db.query(UserAccount).filter_by(email="new.person@noor.example").one()
        assert made.role == "viewer" and made.username == "new.person" and made.tenant_id == "noor"
        assert db.query(AuditLog).filter_by(action="sso_refused").count() == 5


def test_a_sign_in_not_started_in_this_browser_is_refused(hospital):
    client, idp, admin = hospital
    connect(client, admin)
    start = client.post("/v1/auth/sso/start", json={"email": "nurse@noor.example"}).json()
    state = parse_qs(urlsplit(start["url"]).query)["state"][0]
    code = idp.issue(start["url"], email="nurse@noor.example")
    client.cookies.clear()  # another browser (a login-CSRF attempt) has no cookie
    res = client.get("/v1/auth/sso/callback", params={"code": code, "state": state}, follow_redirects=False)
    assert res.headers["location"].endswith("/login?sso=sso_state")
    cancelled = client.get("/v1/auth/sso/callback", params={"error": "access_denied"}, follow_redirects=False)
    assert cancelled.headers["location"].endswith("/login?sso=sso_cancelled")


def test_only_invited_people_join_unless_the_hospital_allows_its_domain(hospital):
    client, idp, admin = hospital
    connect(client, admin)
    res, _, _ = sign_in(client, idp, email="stranger@noor.example")
    assert res.headers["location"].endswith("/login?sso=sso_no_account")
    nurse, _, _ = sign_in(client, idp, email="nurse@noor.example", console="admin")
    fragment = parse_qs(urlsplit(nurse.headers["location"]).fragment)
    assert fragment["c"] == ["app"] and fragment["r"] == ["operator"]  # not an admin: the app, not the console


def test_enforcing_it_stops_staff_passwords_but_never_the_admins(hospital):
    client, idp, admin = hospital
    connect(client, admin, enforce=True)
    staff = client.post("/v1/auth/login", json={"username": "noor.nurse", "password": PASSWORD})
    assert staff.status_code == 403 and staff.json()["error"]["code"] == "sso_required"
    boss = client.post("/v1/auth/login", json={"username": "noor.admin", "password": PASSWORD, "console": "admin"})
    assert boss.status_code == 200
    owner = {"Authorization": "Bearer " + create_token(secret_value(client.app.state.settings.jwt_secret), "khaled", "teriaq", "admin",
                                                         console="admin")}
    client.app.state.settings.platform_tenant = "teriaq"
    off = client.put("/v1/owner/tenants/noor/sso", headers=owner, json={"enforce": False})
    assert off.status_code == 200 and off.json()["connection"]["enforce"] is False
    assert client.post("/v1/auth/login", json={"username": "noor.nurse", "password": PASSWORD}).status_code == 200
    assert client.get("/v1/owner/tenants/noor", headers=owner).json()["sso"]["provider"] == "entra"


def test_the_connection_is_checked_before_it_is_saved(hospital):
    client, idp, admin = hospital
    assert connect(client, admin, directory="not-a-guid").json()["error"]["code"] == "invalid_sso"
    assert connect(client, admin, domains=["not a domain"]).json()["error"]["code"] == "invalid_sso"
    idp.down = True
    assert connect(client, admin).json()["error"]["code"] == "sso_discovery"
    idp.down = False
    assert connect(client, admin, client_secret=None).json()["error"]["code"] == "invalid_sso"  # needed the first time
    assert connect(client, admin).status_code == 200
    assert connect(client, admin, client_secret=None, enforce=True).status_code == 200  # kept from before
    other = {"Authorization": "Bearer " + create_token(secret_value(client.app.state.settings.jwt_secret), "x", "other", "admin",
                                                         console="admin")}
    taken = connect(client, other)
    assert taken.status_code == 409 and taken.json()["error"]["code"] == "sso_domain_taken"
    assert client.post("/v1/auth/sso/start", json={"email": "a@unknown.example"}).json()["error"]["code"] == "sso_none"
    helper = {"Authorization": "Bearer " + create_token(secret_value(client.app.state.settings.jwt_secret), "support", "noor", "admin",
                                                          console="admin", support=1)}
    assert connect(client, helper).status_code in (401, 403)


def test_google_workspace_needs_its_hosted_domain(hospital):
    client, _, admin = hospital
    google = FakeProvider(issuer=sso.GOOGLE_ISSUER)
    client.app.state.sso_http = httpx.Client(transport=httpx.MockTransport(google.handler))
    sso.clear_caches()
    assert connect(client, admin, provider="google", directory=None).status_code == 200
    personal, _, _ = sign_in(client, google, email="nurse@noor.example", email_verified=True)  # no hd: a personal account
    assert personal.headers["location"].endswith("/login?sso=sso_wrong_org")
    managed, _, _ = sign_in(client, google, email="nurse@noor.example", email_verified=True, hd="noor.example")
    assert urlsplit(managed.headers["location"]).path == "/sso"


def _later():
    from datetime import UTC, datetime, timedelta

    return datetime.now(UTC) + timedelta(days=3)
