"""Signing in with the hospital's own accounts (OpenID Connect; docs/SECURITY.md, "Hospital sign-in (SSO)").

A hospital that runs Microsoft Entra ID (Microsoft 365), Google Workspace or another OpenID provider connects it once
(its admin registers Teriaq there and pastes the client id and secret); its people then sign in with their work
account, and leaving the hospital's directory ends their access. The flow and its checks follow OpenID Connect Core
and RFC 7636 (PKCE), as Microsoft's and Google's documents describe:

- authorization code flow from the server (a confidential client: the secret never reaches the browser) with PKCE
  (S256), a one-time `state` kept on the server for ten minutes and bound to the browser by a cookie, and a `nonce`;
- the ID token's signature against the provider's published keys (RS256/ES256 only), then `iss` (the discovered
  issuer, exactly), `aud` (the client id), `exp`/`iat` (a minute of leeway) and the `nonce`;
- Entra: the token's `tid` must be the hospital's directory (a single-tenant app); Google: `email_verified` and the
  `hd` claim must name one of the hospital's domains (an e-mail's domain alone does not prove the account is managed);
  any other provider: a verified e-mail;
- the e-mail's domain must be one the hospital declared (each domain belongs to one hospital only);
- the person is the hospital's account with that e-mail, or a pending invitation to it, or (when the hospital allows
  it) a new account with the role it chose; never another hospital's.

The provider's own policies (its MFA, conditional access) are what protect these sign-ins, so Teriaq's two-step code
is not asked again. When the hospital enforces it, its staff can no longer sign in with a password; its
administrators still can (with two-step sign-in), so a provider outage never locks the hospital out.
"""

from __future__ import annotations

import base64
import hashlib
import re
import secrets
import time
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import urlencode

import httpx
import jwt

PROVIDERS = ("entra", "google", "oidc")
JOIN = ("invited", "domain")
ALGORITHMS = ("RS256", "ES256")
GOOGLE_ISSUER = "https://accounts.google.com"
STATE_MINUTES = 10
CACHE_SECONDS = 3600.0
_DOMAIN = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class SsoError(ValueError):
    """The sign-in or the connection cannot go on; `code` is the error code the app words."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Discovery:
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str


@dataclass(frozen=True)
class Person:
    email: str
    name: str
    subject: str


# ---- the connection's settings ----------------------------------------------------------------------------------

def issuer_for(provider: str, issuer: str | None, directory: str | None) -> str:
    """The issuer to discover: Entra from the hospital's directory (tenant) id, Google's fixed one, or the one given."""
    if provider == "entra":
        tenant = (directory or "").strip().lower()
        if not _GUID.match(tenant):
            raise SsoError("invalid_sso", "the Entra directory (tenant) id is a GUID such as 0f1e2d3c-...")
        return f"https://login.microsoftonline.com/{tenant}/v2.0"
    if provider == "google":
        return GOOGLE_ISSUER
    value = (issuer or "").strip().rstrip("/")
    if not value.startswith("https://"):
        raise SsoError("invalid_sso", "the issuer is the provider's https address")
    return value


def clean_domains(domains: list[str]) -> list[str]:
    out = []
    for raw in domains:
        domain = raw.strip().lower().lstrip("@")
        if not domain:
            continue
        if not _DOMAIN.match(domain):
            raise SsoError("invalid_sso", f"{raw!r} is not a domain such as hospital.sa")
        out.append(domain)
    if not out:
        raise SsoError("invalid_sso", "name at least one e-mail domain of the hospital")
    return list(dict.fromkeys(out))


@lru_cache(maxsize=4)
def _fernet(hash_secret: str):
    from cryptography.fernet import Fernet

    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(f"{hash_secret}:sso-secret".encode()).digest()))


def seal(secret: str, hash_secret: str) -> str:
    return _fernet(hash_secret).encrypt(secret.encode()).decode("ascii")


def unseal(sealed: str, hash_secret: str) -> str:
    from cryptography.fernet import InvalidToken

    try:
        return _fernet(hash_secret).decrypt(sealed.encode("ascii")).decode()
    except InvalidToken as exc:
        raise SsoError("sso_config", "the stored client secret cannot be read (the server's hash secret changed)") from exc


# ---- discovery and keys -----------------------------------------------------------------------------------------

_discovered: dict[str, tuple[float, Discovery]] = {}
_keys: dict[str, tuple[float, dict]] = {}


def discover(issuer: str, http: httpx.Client) -> Discovery:
    """The provider's endpoints (OpenID Connect Discovery), cached an hour; its issuer must be the one asked for."""
    now = time.monotonic()
    cached = _discovered.get(issuer)
    if cached and now - cached[0] < CACHE_SECONDS:
        return cached[1]
    try:
        res = http.get(f"{issuer}/.well-known/openid-configuration", timeout=10.0)
        res.raise_for_status()
        doc = res.json()
        found = Discovery(doc["issuer"].rstrip("/"), doc["authorization_endpoint"], doc["token_endpoint"], doc["jwks_uri"])
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise SsoError("sso_discovery", f"the provider at {issuer} did not answer its OpenID configuration") from exc
    if found.issuer != issuer.rstrip("/"):
        raise SsoError("sso_discovery", "the provider's configuration names another issuer")
    _discovered[issuer] = (now, found)
    return found


def _key_set(uri: str, http: httpx.Client, refresh: bool = False) -> dict:
    now = time.monotonic()
    cached = _keys.get(uri)
    if cached and not refresh and now - cached[0] < CACHE_SECONDS:
        return cached[1]
    try:
        res = http.get(uri, timeout=10.0)
        res.raise_for_status()
        keys = {k["kid"]: k for k in res.json()["keys"] if "kid" in k}
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise SsoError("sso_failed", "the provider's signing keys could not be read") from exc
    _keys[uri] = (now, keys)
    return keys


def clear_caches() -> None:
    _discovered.clear()
    _keys.clear()


# ---- the flow -----------------------------------------------------------------------------------------------------

def new_login() -> tuple[str, str, str]:
    """state, nonce and the PKCE verifier (each 256 random bits)."""
    return secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(48)


def state_key(state: str) -> str:
    return hashlib.sha256(state.encode()).hexdigest()


def challenge_of(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


def authorize_url(found: Discovery, client_id: str, redirect_uri: str, state: str, nonce: str, verifier: str,
                  provider: str, domains: list[str], login_hint: str | None) -> str:
    params = {"response_type": "code", "client_id": client_id, "redirect_uri": redirect_uri,
              "scope": "openid email profile", "state": state, "nonce": nonce,
              "code_challenge": challenge_of(verifier), "code_challenge_method": "S256", "prompt": "select_account"}
    if login_hint:
        params["login_hint"] = login_hint
    if provider == "google" and len(domains) == 1:
        params["hd"] = domains[0]  # a hint for Google's account chooser; the token's hd is still checked
    return f"{found.authorization_endpoint}?{urlencode(params)}"


def exchange(found: Discovery, http: httpx.Client, *, code: str, verifier: str, redirect_uri: str, client_id: str,
             client_secret: str) -> str:
    """The authorization code for the ID token (client_secret_post, with the PKCE verifier)."""
    try:
        res = http.post(found.token_endpoint, timeout=15.0, data={
            "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri, "client_id": client_id,
            "client_secret": client_secret, "code_verifier": verifier}, headers={"Accept": "application/json"})
        body = res.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise SsoError("sso_failed", "the provider did not answer the sign-in") from exc
    if res.status_code != 200 or "id_token" not in body:
        raise SsoError("sso_failed", f"the provider refused the sign-in ({body.get('error', res.status_code)})")
    return str(body["id_token"])


def validate(id_token: str, found: Discovery, http: httpx.Client, *, client_id: str, nonce: str, provider: str,
             directory: str | None, domains: list[str], now: float | None = None) -> Person:
    """The person the provider vouches for, after every check of the module's list."""
    try:
        header = jwt.get_unverified_header(id_token)
    except jwt.PyJWTError as exc:
        raise SsoError("sso_failed", "the provider's answer is not a token") from exc
    alg, kid = header.get("alg"), header.get("kid")
    if alg not in ALGORITHMS:
        raise SsoError("sso_failed", f"tokens signed with {alg} are not accepted")
    keys = _key_set(found.jwks_uri, http)
    if kid not in keys:
        keys = _key_set(found.jwks_uri, http, refresh=True)  # the provider rotated its keys
    if kid not in keys:
        raise SsoError("sso_failed", "the token was signed with an unknown key")
    try:
        key = jwt.PyJWK(keys[kid], algorithm=alg).key
        claims = jwt.decode(id_token, key, algorithms=[alg], audience=client_id, issuer=found.issuer, leeway=60,
                            options={"require": ["exp", "iat", "iss", "aud", "sub"]})
    except jwt.PyJWTError as exc:
        raise SsoError("sso_failed", f"the token did not pass its checks ({type(exc).__name__})") from exc
    if claims.get("nonce") != nonce:
        raise SsoError("sso_failed", "the token was not made for this sign-in")
    if provider == "entra":
        if str(claims.get("tid", "")).lower() != (directory or "").lower():
            raise SsoError("sso_wrong_org", "this account belongs to another organization's directory")
        email = str(claims.get("email") or claims.get("preferred_username") or "")
    elif provider == "google":
        if claims.get("email_verified") is not True or str(claims.get("hd", "")).lower() not in domains:
            raise SsoError("sso_wrong_org", "this Google account is not one of the hospital's Workspace accounts")
        email = str(claims.get("email") or "")
    else:
        if claims.get("email_verified") is False:
            raise SsoError("sso_wrong_org", "the provider has not verified this e-mail")
        email = str(claims.get("email") or "")
    email = email.strip().lower()
    if "@" not in email or email.rsplit("@", 1)[1] not in domains:
        raise SsoError("sso_wrong_org", "this e-mail is not in one of the hospital's domains")
    name = str(claims.get("name") or email.split("@")[0])[:100]
    return Person(email=email, name=name, subject=str(claims["sub"]))


def payload(row) -> dict | None:
    """A connection as the consoles show it (never its secret)."""
    if row is None:
        return None
    from rcm.jsonutil import json_safe

    return json_safe({"provider": row.provider, "issuer": row.issuer, "directory": row.directory,
                      "client_id": row.client_id, "has_secret": bool(row.client_secret), "domains": row.domains,
                      "join": row.join, "default_role": row.default_role, "enforce": row.enforce, "active": row.active,
                      "updated_by": row.updated_by, "updated_at": row.updated_at, "last_used_at": row.last_used_at})
