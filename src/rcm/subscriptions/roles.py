"""Each person's role in each service (docs/access_model.md, "Roles per service").

A service has ordered roles; the top one may also do what only it may (approve a recovery package, approve a
dictation's codes). A person's account says their role in each service (`service_roles`); a service missing from the
map is not theirs. Accounts made before service roles keep their old meaning: an administrator has every top role, a
viewer views, an operator (or a branch admin) has the top role of the services they were given.

A route needs a level of its service: reading needs the first role, changing needs the second, and the few routes of
a higher role are listed here (`TOP_ROUTES`, with the level each needs).

Denial Recovery has two desks (docs/recovery_change_plan.md C8, C22): the rejections & coding specialist's, whose
lines the approver (the claims manager) decides, and the claims physician's, whose clinical lines only the physician
decides. Both reach the deciding routes; the route then checks the desk of what is decided (`desks`).
"""

from __future__ import annotations

import re

LEVELS: dict[str, tuple[str, ...]] = {
    "recovery": ("viewer", "preparer", "physician", "approver"),
    "claims": ("viewer", "user"),
    "prior_auth": ("viewer", "user"),
    "documentation": ("viewer", "coder", "clinician"),
    "insights": ("viewer", "user"),
}
SPECIALIST_DESK, PHYSICIAN_DESK = "specialist", "physician"
DESK_OF_ROLE = {"approver": SPECIALIST_DESK, "physician": PHYSICIAN_DESK}  # the recovery role that decides each desk
# (method, path) -> the service and the level it needs (None: the top one)
TOP_ROUTES: list[tuple[str, re.Pattern[str], str, str | None]] = [
    # the deciding routes: the physician's level reaches them, the route checks the desk (`desks`)
    ("POST", re.compile(r"^/v1/recovery/packages/\d+/(approve|reject|sent)$"), "recovery", "physician"),
    ("POST", re.compile(r"^/v1/recovery/lines/(writeoff|patient|reopen|valid)$"), "recovery", "physician"),
    ("POST", re.compile(r"^/v1/recovery/batch/approve$"), "recovery", "physician"),
    ("POST", re.compile(r"^/v1/recovery/links/\d+/(take|close)$"), "recovery", "physician"),
    ("POST", re.compile(r"^/v1/recovery/cards/[^/]+/versions/\d+/(approve|activate)$"), "recovery", "physician"),
    ("POST", re.compile(r"^/v1/dictation/encounters/[^/]+/approve-and-predict$"), "documentation", None),
]
# ready-made maps the admin starts from (each one can then be changed service by service)
TEMPLATES: dict[str, dict[str, str]] = {
    "claims_officer": {"recovery": "preparer", "claims": "user", "prior_auth": "user", "insights": "viewer"},
    "recovery_approver": {"recovery": "approver", "claims": "viewer", "insights": "user"},
    "claims_physician": {"recovery": "physician", "documentation": "clinician", "insights": "viewer"},
    "clinician": {"documentation": "clinician"},
    "coder": {"documentation": "coder", "claims": "user", "prior_auth": "user"},
    "viewer": {s: "viewer" for s in LEVELS},
}


class RoleError(ValueError):
    """A map of service roles that cannot be (the message says why)."""


def clean(raw: dict | None, offered: list[str] | None = None) -> dict[str, str] | None:
    """A valid map (or None): known services, known roles, and only the organization's services when given."""
    if raw is None:
        return None
    out = {}
    for service, role in raw.items():
        if service not in LEVELS:
            raise RoleError(f"{service} is not a service")
        if role not in LEVELS[service]:
            raise RoleError(f"{role} is not a role of {service} (one of {', '.join(LEVELS[service])})")
        if offered is not None and service not in offered:
            raise RoleError(f"{service} is not one of your organization's services")
        out[service] = role
    return out


def effective(role: str, service_roles: dict | None, services: list | None, service: str) -> str | None:
    """This person's role in the service, or None when it is not theirs."""
    if service not in LEVELS:
        return None
    if role == "admin":
        return LEVELS[service][-1]
    if service_roles is not None:
        return service_roles.get(service)
    if services is not None and service not in services:
        return None
    return LEVELS[service][0] if role == "viewer" else LEVELS[service][-1]


def services_of(role: str, service_roles: dict | None, services: list | None) -> list[str] | None:
    """The services this person may use at all (None = every one of the organization's)."""
    if role == "admin":
        return None
    if service_roles is not None:
        return [s for s in LEVELS if s in service_roles]
    return list(services) if services is not None else None


def needed(method: str, path: str, service: str) -> int:
    """The level of `service` this call needs: 0 reads, 1 changes, the listed level for the listed routes."""
    for want, pattern, top, at in TOP_ROUTES:
        if want == method and top == service and pattern.search(path):
            return LEVELS[service].index(at) if at else len(LEVELS[service]) - 1
    return 0 if method in ("GET", "HEAD", "OPTIONS") else 1


def level(service: str, role: str | None) -> int:
    return -1 if role is None or role not in LEVELS.get(service, ()) else LEVELS[service].index(role)


def desks(role: str, service_roles: dict | None, services: list | None) -> frozenset[str]:
    """The Denial Recovery desks whose lines and packages this person decides: the approver the specialist's, the claims
    physician the clinical one, an administrator both. An account made before service roles keeps its old meaning (an
    operator approved everything), as does a principal with no account (an API key, a test token)."""
    if role == "admin":
        return frozenset((SPECIALIST_DESK, PHYSICIAN_DESK))
    if service_roles is not None:
        desk = DESK_OF_ROLE.get(service_roles.get("recovery") or "")
        return frozenset((desk,)) if desk else frozenset()
    if role == "viewer" or (services is not None and "recovery" not in services):
        return frozenset()
    return frozenset((SPECIALIST_DESK, PHYSICIAN_DESK))
