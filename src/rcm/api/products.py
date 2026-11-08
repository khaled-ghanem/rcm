"""Deployment boundaries for independently hosted products using the shared codebase.

The suite remains the default, including the existing demo. Restricted deployments publish an explicit set of
routes; a new unrelated endpoint stays unavailable until its product boundary is reviewed. These boundaries limit
what runs on a server, while tenant subscriptions and user permissions still decide who may use it.
"""

from __future__ import annotations

import re
from typing import Literal

from fastapi import FastAPI
from fastapi.routing import APIRoute

ProductProfile = Literal["suite", "recovery", "prediction", "control"]

PROFILE_SERVICES: dict[str, frozenset[str]] = {
    "suite": frozenset({"recovery", "prior_auth", "claims", "documentation", "insights"}),
    "recovery": frozenset({"recovery"}),
    "prediction": frozenset({"prior_auth", "claims"}),
    "control": frozenset(),
}

# Shared administration is required even for machine integrations: each organization owns its people, keys and
# subscriptions. Public demo access and the marketing site's booking are intentionally absent here.
_CONTROL = re.compile(
    r"^/(healthz|readyz)$|^/v1/("
    r"me(/(sites|sessions|mfa(/.*)?|trusted-browsers))?"
    r"|auth/(options|login|refresh|logout|mfa(/.*)?|invitations/[^/]+|sso/(start|callback))"
    r"|admin/(users(/.*)?|sites(/.*)?|invitations(/.*)?|api-keys(/.*)?|audit"
    r"|support-sessions(/.*)?|subscription(/.*)?|sso|settings(/(network|support|mfa))?)"
    r"|owner/(audit|pricing(/quote)?|reminders/run|tenants(/[^/]+(/(services/[^/]+|network"
    r"|sites(/[^/]+)?|invitations(/[^/]+)?|support(/[^/]+/end)?|audit|sso|mfa"
    r"|users/[^/]+/mfa/reset))?)?))$"
)
_RECOVERY = re.compile(
    r"^/v1/(recovery/.*|ask/[^/]+(/(open|answer))?|me/(payers|departments)"
    r"|admin/(kb/.*|settings/recovery)|outcomes/recovery/.*"
    r"|owner/tenants/[^/]+/pilot(/purge)?)$"
)
_PREDICTION_ADMIN = re.compile(
    r"^/v1/(models|admin/(model(/.*)?|reload|rules(/.*)?|member-history|kb/.*)"
    r"|owner/tenants/[^/]+/(model(/[^/]+)?|history(/[^/]+)?|training)"
    r"|mapping(/.*)?|review/names|reference/options)$"
)
_CODE_LOOKUP = re.compile(r"^/v1/codes/(search|icd/[^/]+|sbs/[^/]+)$")


def route_enabled(profile: ProductProfile, method: str, path: str) -> bool:
    if profile == "suite":
        return True
    if profile == "control":
        return path in {"/healthz", "/readyz", "/v1/me", "/v1/site"} or bool(re.fullmatch(
            r"/v1/(control/.*|auth/(options|login|refresh|logout|mfa(/.*)?)|me/(sessions|mfa(/.*)?|trusted-browsers))", path))
    if path == "/v1/admin/api-usage" or re.fullmatch(r"/v1/owner/tenants/[^/]+/(api-usage|api-plans/[^/]+)", path):
        return True
    if re.fullmatch(r"/v1/workspace(/(members|claim-ownership|transfer))?|/v1/owner/tenants/[^/]+/workspace-owner", path):
        return True
    if path.startswith("/v1/privacy/"):
        return True
    if method == "GET" and path == "/v1/site":
        return True
    if _CONTROL.fullmatch(path):
        return True
    if profile == "recovery":
        if _RECOVERY.fullmatch(path):
            return True
        # Claim storage belongs to Recovery too. The prediction endpoints do not.
        return bool((method == "GET" and path in {"/v1/claims", "/v1/claims/{claim_ref}"})
                    or (method == "DELETE" and path == "/v1/claims/{claim_ref}")
                    or (method == "POST" and path in {"/v1/claims/upload", "/v1/claims/upload/preview",
                                                       "/v1/claims/{claim_ref}/documents"}))
    return bool(
        (method == "POST" and path in {"/v1/score", "/v1/claims/check"})
        or (method == "GET" and _CODE_LOOKUP.fullmatch(path))
        or _PREDICTION_ADMIN.fullmatch(path)
    )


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
