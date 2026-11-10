"""Deployment boundaries: one profile per service, all built from the same codebase (docs/ARCHITECTURE.md).

`suite` publishes everything and serves the demo. Every other profile publishes an explicit set of routes, so a new
endpoint stays unavailable until its service's boundary is reviewed. These boundaries limit what runs on a server;
tenant subscriptions and user permissions still decide who may use it.
"""

from __future__ import annotations

import re

from fastapi import FastAPI
from fastapi.routing import APIRoute

from rcm.config.settings import API_PROFILES, ProductProfile

__all__ = ["API_PROFILES", "PROFILE_SERVICES", "ProductProfile", "restrict_routes", "route_enabled"]

PROFILE_SERVICES: dict[str, frozenset[str]] = {
    "suite": frozenset({"recovery", "prior_auth", "claims", "documentation", "insights"}),
    "recovery": frozenset({"recovery"}),
    "insights": frozenset({"insights"}),
    "prior_auth": frozenset({"prior_auth"}),
    "claims": frozenset({"claims"}),
    "documentation": frozenset({"documentation"}),
    "control": frozenset(),
}

# Shared administration is required even for machine integrations: each organization owns its people, keys and
# subscriptions. Public demo access and the marketing site's booking are intentionally absent here.
_SHARED = re.compile(
    r"^/(healthz|readyz)$|^/v1/("
    r"me(/(sites|sessions|mfa(/.*)?|trusted-browsers))?"
    r"|auth/(options|login|refresh|logout|mfa(/.*)?|invitations/[^/]+|sso/(start|callback))"
    r"|admin/(users(/.*)?|sites(/.*)?|invitations(/.*)?|api-keys(/.*)?|audit|api-usage"
    r"|support-sessions(/.*)?|subscription(/.*)?|sso|settings(/(network|support|mfa))?)"
    r"|owner/(audit|pricing(/quote)?|reminders/run|tenants(/[^/]+(/(services/[^/]+|network"
    r"|sites(/[^/]+)?|invitations(/[^/]+)?|support(/[^/]+/end)?|audit|sso|mfa|api-usage|api-plans/[^/]+"
    r"|workspace-owner|users/[^/]+/mfa/reset))?)?)"
    r"|workspace(/(members|claim-ownership|transfer))?|privacy/.*)$"
)
_KB = r"admin/kb/.*"
_LOCAL_REVOKE = re.compile(r"^/v1/owner/tenants/[^/]+/api-keys/[^/]+/revoke$")  # the operator's emergency revoke
_CODE_LOOKUP = re.compile(r"^/v1/codes/(search|icd/[^/]+|sbs/[^/]+)$")
_RECOVERY = re.compile(
    rf"^/v1/(recovery/.*|ask/[^/]+(/(open|answer))?|me/(payers|departments)|{_KB}|admin/settings/recovery"
    r"|owner/tenants/[^/]+/pilot(/purge)?)$"
)
# Stored claims: Recovery works its denials from them; Claim Check reads them as the check's history.
_CLAIMS_STORAGE = {("GET", "/v1/claims"), ("GET", "/v1/claims/{claim_ref}"), ("DELETE", "/v1/claims/{claim_ref}"),
                   ("POST", "/v1/claims/upload"), ("POST", "/v1/claims/upload/preview")}
_INSIGHTS = {("GET", "/v1/outcomes/intelligence"), ("GET", "/v1/outcomes/lines"), ("POST", "/v1/batches"),
             ("GET", "/v1/batches"), ("GET", "/v1/batches/{batch_id}"), ("GET", "/v1/batches/{batch_id}/result"),
             ("GET", "/v1/batches/{batch_id}/summary"), ("GET", "/v1/batches/{batch_id}/lines")}
_PRIOR_AUTH = re.compile(
    rf"^/v1/(score|models|review/names|reference/options|mapping(/.*)?|{_KB}"
    r"|admin/(model(/.*)?|reload|rules(/.*)?|member-history)"
    r"|owner/tenants/[^/]+/(model(/[^/]+)?|history(/[^/]+)?|training))$"
)
_CLAIMS = re.compile(rf"^/v1/(claims/check|codes/mappings(/.*)?|{_KB})$")
_DOCUMENTATION = re.compile(r"^/v1/dictation/(process|encounters(/[^/]+(/approve-and-predict)?)?"
                            r"|samples(/upload)?)$")


def route_enabled(profile: ProductProfile, method: str, path: str) -> bool:
    if profile == "suite":
        return True
    if profile == "control":
        return path in {"/healthz", "/readyz", "/v1/me", "/v1/site"} or bool(re.fullmatch(
            r"/v1/(control/.*|auth/(options|login|refresh|logout|mfa(/.*)?)|me/(sessions|mfa(/.*)?|trusted-browsers))", path))
    if _SHARED.fullmatch(path) or (method == "GET" and path == "/v1/site"):
        return True
    if profile in API_PROFILES and method == "POST" and _LOCAL_REVOKE.fullmatch(path):
        return True
    if profile == "recovery":
        return bool(_RECOVERY.fullmatch(path)) or (method, path) in _CLAIMS_STORAGE or (
            method == "POST" and path == "/v1/claims/{claim_ref}/documents")
    if profile == "insights":
        return (method, path) in _INSIGHTS
    lookup = method == "GET" and bool(_CODE_LOOKUP.fullmatch(path))
    if profile == "prior_auth":
        return lookup or bool(_PRIOR_AUTH.fullmatch(path))
    if profile == "claims":
        return lookup or bool(_CLAIMS.fullmatch(path)) or (method, path) in _CLAIMS_STORAGE
    if profile == "documentation":
        return lookup or bool(_DOCUMENTATION.fullmatch(path))
    return False


def restrict_routes(app: FastAPI, profile: ProductProfile) -> None:
    """Remove unavailable operations from both dispatch and generated OpenAPI, before serving requests."""
    if profile == "suite":
        return
    kept = []
    for route in app.router.routes:
        if isinstance(route, APIRoute):
            methods = {m for m in route.methods or set() if route_enabled(profile, m, route.path)}
            if not methods:
                continue
            route.methods = methods
        kept.append(route)
    app.router.routes[:] = kept
    app.openapi_schema = None
