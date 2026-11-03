"""Each person's role in each service (docs/access_model.md, "Roles per service").

A service has ordered roles; the top one may also do what only it may (approve a recovery package, approve a
dictation's codes). A person's account says their role in each service (`service_roles`); a service missing from the
map is not theirs. Accounts made before service roles keep their old meaning: an administrator has every top role, a
viewer views, an operator (or a branch admin) has the top role of the services they were given.

A route needs a level of its service: reading needs the first role, changing needs the second, and the few routes of
the top role are listed here (`TOP_ROUTES`).
"""

from __future__ import annotations

import re

LEVELS: dict[str, tuple[str, ...]] = {
    "recovery": ("viewer", "preparer", "approver"),
    "claims": ("viewer", "user"),
    "prior_auth": ("viewer", "user"),
    "documentation": ("viewer", "coder", "clinician"),
    "insights": ("viewer", "user"),
}
# (method, path) -> the service whose top role it needs
TOP_ROUTES: list[tuple[str, re.Pattern[str], str]] = [
    ("POST", re.compile(r"^/v1/recovery/packages/\d+/(approve|reject|sent)$"), "recovery"),
    ("POST", re.compile(r"^/v1/recovery/lines/(writeoff|patient|reopen)$"), "recovery"),  # the manager's decisions
    ("POST", re.compile(r"^/v1/recovery/batch/approve$"), "recovery"),
    ("POST", re.compile(r"^/v1/dictation/encounters/[^/]+/approve-and-predict$"), "documentation"),
]
# ready-made maps the admin starts from (each one can then be changed service by service)
TEMPLATES: dict[str, dict[str, str]] = {
    "claims_officer": {"recovery": "preparer", "claims": "user", "prior_auth": "user", "insights": "viewer"},
    "recovery_approver": {"recovery": "approver", "claims": "viewer", "insights": "user"},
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
    """The level of `service` this call needs: 0 reads, 1 changes, the top level for the listed routes."""
    for want, pattern, top in TOP_ROUTES:
        if want == method and top == service and pattern.search(path):
            return len(LEVELS[service]) - 1
    return 0 if method in ("GET", "HEAD", "OPTIONS") else 1


def level(service: str, role: str | None) -> int:
    return -1 if role is None or role not in LEVELS.get(service, ()) else LEVELS[service].index(role)
