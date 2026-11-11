"""Deploy and retire a whole service on the main server from Control, with one button each (step C.5).

One deployment per service, shared by every client of it: organizations, subscriptions and keys reach it through
Control's signed pull. Control refuses to deploy a service that no organization has an active subscription to.

Deploy, step by step, each one a row of Control's audit and none carrying a secret:
1. provision: Control makes the service's Deployment row (disabled until it enrolls) and a one-time enrollment code
   (random, kept only as an HMAC, single use, 15 minutes), and sends `provision <service> <code>` through the one SSM
   document. On the server, teriaq-action makes the folder and the service's secrets there, then exchanges the code
   over HTTPS at POST /v1/control/enroll for the deployment's agent key. Secrets never travel through AWS: the code is
   useless after use or expiry, and the key comes back on the HTTPS answer only.
2. routes: the hostname's route on the main server's tunnel and its DNS CNAME, through Cloudflare's API
   (rcm.control.cloudflare), every other route kept; the three APIs share the gateway's one hostname, added once.
   Without a Cloudflare token Control shows the exact manual steps instead and goes on.
3. deploy: `deploy <service> <tag>`, the release the owner chose; the service runs when its /readyz answers.
Retire backs up and stops the service on the server (volumes and folder kept), then removes its route (the gateway's
only with the last API service) and disables its Deployment row. The steps advance when an action ends: the page asks
for progress, and rcm.control.server closes the action and calls `advance`.
"""

from __future__ import annotations

import secrets
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from fastapi import Depends, FastAPI, Request
from sqlalchemy import select, update

from rcm.config.settings import secret_value
from rcm.control import cloudflare
from rcm.control.keys import public_of
from rcm.control.models import Deployment, Enrollment, Organization, ServiceState, ServiceSubscription
from rcm.control.schemas import EnrollIn, ServiceDeployIn
from rcm.control.server import instance_id, send
from rcm.control.service import audit
from rcm.control.slots import API_SERVICES, SERVICES, SLOTS
from rcm.platform.errors import ApiError, RateLimiter
from rcm.platform.identity import User, require_owner
from rcm.platform.metering.service import digest, utc

CODE_MINUTES = 15
NAMES = {"recovery": "Recovery", "insights": "Insights", "prior_auth": "Prior auth API", "claims": "Claims API",
         "documentation": "Documentation API"}
LIVE = ("deploying", "running", "retiring")  # a service that holds its route, or is about to
Service = Literal["recovery", "insights", "prior_auth", "claims", "documentation"]
ENROLL_PER_MINUTE = 10


def _code(exc: ApiError) -> str:
    detail = exc.detail
    return str(detail.get("code")) if isinstance(detail, dict) else "error"


def _state(db, service: str) -> ServiceState:
    row = db.get(ServiceState, service)
    if row is None:
        row = ServiceState(service=service, state="not_deployed")
        db.add(row)
        db.flush()
    return row


def subscribed(db, service: str, today: date | None = None) -> bool:
    """An active organization holds a trial or active subscription to the service today."""
    today = today or datetime.now(UTC).date()
    return db.scalar(select(ServiceSubscription.id).join(Organization, Organization.id == ServiceSubscription.organization_id)
                     .where(ServiceSubscription.service == service, ServiceSubscription.status.in_(("trial", "active")),
                            ServiceSubscription.starts_on <= today, ServiceSubscription.ends_on >= today,
                            Organization.status == "active").limit(1)) is not None


def _host(service: str) -> tuple[str, int]:
    slot = SLOTS[service]
    return slot.hostname, slot.origin_port


def _route_shared(db, service: str) -> bool:
    """An API service's hostname is the gateway's: it stays while another API service still holds it."""
    if service not in API_SERVICES:
        return False
    others = [s for s in API_SERVICES if s != service]
    return db.scalar(select(ServiceState.service).where(ServiceState.service.in_(others), ServiceState.state.in_(LIVE))
                     .limit(1)) is not None


def states(db, settings) -> list[dict]:
    """Each service's state for the page, with the manual Cloudflare steps when Control has no token."""
    rows = {r.service: r for r in db.scalars(select(ServiceState))}
    automatic = cloudflare.configured(settings)
    out = []
    for service in SERVICES:
        row = rows.get(service)
        state = row.state if row else "not_deployed"
        hostname, port = _host(service)
        manual = None
        if not automatic and state in LIVE:
            manual = cloudflare.manual_steps(settings, "remove" if state == "retiring" else "add", hostname, port)
        elif not automatic and state == "retired" and not _route_shared(db, service):
            manual = cloudflare.manual_steps(settings, "remove", hostname, port)
        out.append({"service": service, "state": state, "step": row.step if row else "", "tag": row.tag if row else "",
                    "error": row.error if row else "", "hostname": hostname, "prefix": SLOTS[service].prefix,
                    "deployment_id": row.deployment_id if row else None, "subscribed": subscribed(db, service),
                    "manual": manual})
    return out


def _set(app: FastAPI, service: str, actor: str, *, state: str | None = None, step: str | None = None,
         error: str | None = None, action: str | None = None, detail: dict | None = None) -> None:
    with app.state.sessions.begin() as db:
        row = _state(db, service)
        if state is not None:
            row.state = state
        if step is not None:
            row.step = step
        if error is not None:
            row.error = error[:80]
        row.updated_by = actor
        if action:
            audit(db, actor, action, service, {"service": service, **(detail or {})})


def _routes(app: FastAPI, service: str, actor: str, add: bool) -> bool:
    """Add or remove the service's hostname on Cloudflare; False (state failed, audited by code) when it fails."""
    settings = app.state.settings
    hostname, port = _host(service)
    if not cloudflare.configured(settings):
        _set(app, service, actor, action="service_route_manual", detail={"hostname": hostname, "add": add})
        return True
    with app.state.sessions() as db:
        shared = _route_shared(db, service)
    if not add and shared:
        _set(app, service, actor, action="service_route_kept", detail={"hostname": hostname})
        return True
    factory = getattr(app.state, "cloudflare_http", None)
    try:
        client = cloudflare.Cloudflare(settings, factory() if factory else None)
        client.add_route(hostname, port) if add else client.remove_route(hostname)
    except cloudflare.CloudflareError as exc:
        _set(app, service, actor, state="failed", error=f"cloudflare_{exc.code}",
             action="service_route_failed", detail={"hostname": hostname, "error": exc.code})
        return False
    _set(app, service, actor, action="service_route_added" if add else "service_route_removed",
         detail={"hostname": hostname, "origin": cloudflare.origin(port)})
    return True


def advance(app: FastAPI, deployment: str, action: str, status: str, actor: str) -> None:
    """The next step once a service's action ends (called by rcm.control.server when it closes one)."""
    if deployment not in SLOTS or action not in ("provision", "deploy", "retire"):
        return
    with app.state.sessions() as db:
        row = db.get(ServiceState, deployment)
        current = (row.state, row.step, row.tag) if row else ("not_deployed", "", "")
    state, step, tag = current
    ok = status == "success"
    if action == "provision" and state == "deploying" and step == "provision":
        if not ok:
            _set(app, deployment, actor, state="failed", error="provision_failed", action="service_failed",
                 detail={"step": "provision", "status": status})
            return
        _set(app, deployment, actor, step="routes")
        if not _routes(app, deployment, actor, add=True):
            return
        _set(app, deployment, actor, step="deploy")
        try:
            send(app, actor, deployment, "deploy", tag)
        except ApiError as exc:
            _set(app, deployment, actor, state="failed", error=f"deploy_{_code(exc)}",
                 action="service_failed", detail={"step": "deploy", "status": _code(exc)})
    elif action == "deploy" and state == "deploying" and step == "deploy":
        _set(app, deployment, actor, state="running" if ok else "failed", step="", error="" if ok else "deploy_failed",
             action="service_running" if ok else "service_failed", detail={"tag": tag, "status": status})
    elif action == "retire" and state == "retiring":
        if not ok:
            _set(app, deployment, actor, state="running", step="", error="retire_failed", action="service_failed",
                 detail={"step": "retire", "status": status})
            return
        with app.state.sessions.begin() as db:
            service = _state(db, deployment)
            service.state, service.step = "retired", "routes"
            if service.deployment_id and (node := db.get(Deployment, service.deployment_id)) is not None:
                node.enabled = False  # it no longer reports or pulls; a new deploy enrolls it again
        if _routes(app, deployment, actor, add=False):
            _set(app, deployment, actor, state="retired", step="", error="", action="service_retired")


def _deployment_row(db, service: str, state: ServiceState, settings) -> Deployment:
    """The service's Deployment, made disabled with an unusable key until the server enrolls it."""
    node = db.get(Deployment, state.deployment_id) if state.deployment_id else None
    if node is None:
        slot = SLOTS[service]
        node = Deployment(name=NAMES[service], environment="production", product=service, region="unverified",
                          console_url=f"https://{slot.hostname}{(slot.prefix or '/').rstrip('/')}",
                          key_hash=digest(secret_value(settings.hash_secret), "control", "agent", secrets.token_urlsafe(32)),
                          key_prefix="enrolling", enabled=False)
        db.add(node)
        db.flush()
        state.deployment_id = node.id
    return node


def register_deploy_routes(app: FastAPI) -> None:
    app.state.enroll_limiter = RateLimiter(ENROLL_PER_MINUTE, 60.0)

    def sessions(request: Request):
        return request.app.state.sessions

    @app.post("/v1/control/server/services/{service}/deploy", status_code=202)
    def deploy_service(service: Service, body: ServiceDeployIn, request: Request, user: User = Depends(require_owner)):
        """Provision the service on the main server, give it its hostname, and deploy the release `tag`."""
        settings = request.app.state.settings
        instance_id(settings)  # 503 before anything else when the server is not set up
        at = datetime.now(UTC)
        code = secrets.token_urlsafe(24)  # 32 URL-safe characters, the SSM document's pattern
        with sessions(request).begin() as db:
            if not subscribed(db, service):
                raise ApiError(409, "no_subscription", "No organization has an active subscription to this service")
            state = _state(db, service)
            if state.state in LIVE:
                raise ApiError(409, "service_busy", f"The service is {state.state}; use Deploy to change its release")
            node = _deployment_row(db, service, state, settings)
            # an earlier code for this deployment stops working
            db.execute(update(Enrollment).where(Enrollment.deployment_id == node.id, Enrollment.used_at.is_(None))
                       .values(expires_at=at))
            db.add(Enrollment(deployment_id=node.id, service=service, created_by=user.user_id,
                              code_hash=digest(secret_value(settings.hash_secret), "control", "enroll", code),
                              expires_at=at + timedelta(minutes=CODE_MINUTES)))
            state.state, state.step, state.tag, state.error, state.updated_by = "deploying", "provision", body.tag, "", user.user_id
            audit(db, user.user_id, "service_deploy_requested", service,
                  {"service": service, "tag": body.tag, "deployment_id": node.id, "code_minutes": CODE_MINUTES})
        try:
            action = send(request.app, user.user_id, service, "provision", code=code)
        except ApiError as exc:
            _set(request.app, service, user.user_id, state="failed", error=f"provision_{_code(exc)}")
            raise
        return {"service": service, "state": "deploying", "action": action}

    @app.post("/v1/control/server/services/{service}/retire", status_code=202)
    def retire_service(service: Service, request: Request, user: User = Depends(require_owner)):
        """Back up and stop the service on the server (data kept), then take its hostname away."""
        instance_id(request.app.state.settings)
        with sessions(request).begin() as db:
            state = _state(db, service)
            if state.state not in ("running", "failed"):
                raise ApiError(409, "service_not_running", "Only a running or failed service can be retired")
            db.execute(update(Enrollment).where(Enrollment.service == service, Enrollment.used_at.is_(None))
                       .values(expires_at=datetime.now(UTC)))
            previous = state.state
            state.state, state.step, state.error, state.updated_by = "retiring", "retire", "", user.user_id
            audit(db, user.user_id, "service_retire_requested", service, {"service": service})
        try:
            action = send(request.app, user.user_id, service, "retire")
        except ApiError:
            _set(request.app, service, user.user_id, state=previous, step="")
            raise
        return {"service": service, "state": "retiring", "action": action}

    @app.post("/v1/control/enroll")
    def enroll(body: EnrollIn, request: Request):
        """A newly provisioned service's one call without a sign-in: its one-time code for its agent identity.
        Every refusal looks the same; the code and the key are never logged or audited."""
        settings = request.app.state.settings
        request.app.state.enroll_limiter.check(request.client.host if request.client else "unknown")
        private = secret_value(settings.control_signing_key)
        if not private:
            raise ApiError(503, "signing_key_missing", "Control has no signing key")
        at = datetime.now(UTC)
        code_hash = digest(secret_value(settings.hash_secret), "control", "enroll", body.code)
        key = "tq_agent_" + secrets.token_urlsafe(32)
        refused = None
        with sessions(request).begin() as db:
            row = db.scalar(select(Enrollment).where(Enrollment.code_hash == code_hash))
            if row is None:
                raise ApiError(401, "enrollment_refused", "This enrollment code is not valid")
            fresh = row.used_at is None and utc(row.expires_at) > at
            # single use: the guarded update lets only one caller through, even two at once
            taken = fresh and db.execute(update(Enrollment).where(Enrollment.id == row.id, Enrollment.used_at.is_(None))
                                         .values(used_at=at)).rowcount == 1
            if taken:
                node = db.get(Deployment, row.deployment_id)
                node.key_hash = digest(secret_value(settings.hash_secret), "control", "agent", key)
                node.key_prefix, node.enabled = key[:16], True
                audit(db, "enrollment", "deployment_enrolled", node.id, {"service": row.service, "key_prefix": key[:16]})
            else:
                refused = (row.deployment_id, row.service, "expired" if row.used_at is None and not fresh else "used")
        if refused is not None:
            with sessions(request).begin() as db:
                audit(db, "enrollment", "enrollment_refused", refused[0], {"service": refused[1], "reason": refused[2]})
            raise ApiError(401, "enrollment_refused", "This enrollment code is not valid")
        return {"agent_url": f"{settings.control_public_url}/v1/control/ingest", "agent_key": key,
                "public_key": public_of(private)}
