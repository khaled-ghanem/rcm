"""Each single-service deployment pulls its entitlements from Control and enforces them locally.

The operations worker fetches the signed snapshot every RCM_ENTITLEMENT_SYNC_SECONDS (rcm.control.pull). Nothing is
applied unless the Ed25519 signature verifies with RCM_CONTROL_PUBLIC_KEY, the snapshot names this deployment's
service, it was issued within 300 s of now and its version is not older than the one applied. A valid snapshot is
applied in one transaction to `tenants`, `subscriptions`, `api_usage_plans` and `api_keys`, and kept, with its
signature, in `platform_settings`. A rejected one changes nothing and is logged by its reason code only.

Keys arrive as SHA-256 hashes (never keys). A key revoked on this deployment in an emergency stays revoked whatever a
later snapshot says. In prod, a service profile whose last valid snapshot is older than RCM_ENTITLEMENT_GRACE_HOURS is
stale: its data routes answer 503 `entitlements_stale` (rcm.api.app).
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlsplit, urlunsplit

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from sqlalchemy import select

from rcm.config.settings import SERVICE_PROFILES, secret_value
from rcm.db.models import ApiKey, AuditLog, PlatformSetting, Subscription, Tenant
from rcm.platform.metering.models import UsagePlan
from rcm.platform.operations.agent import safe_endpoint

log = logging.getLogger(__name__)

SETTING = "control_entitlements"
CLOCK_SECONDS = 300
FROM_CONTROL = "control"  # created_by / updated_by of every row a snapshot writes
SUSPENDED = ("suspended", "cancelled")


class Rejected(Exception):
    """A snapshot that is not applied; `reason` is a fixed code, safe to log."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


PULL_PATH = "/v1/control/entitlements"


def pull_url(agent_url: str, path: str = PULL_PATH) -> str:
    """The pull lives next to the ingest route on Control's own host (the demo's keys: rcm.platform.operations.demo_keys)."""
    parts = urlsplit(safe_endpoint(agent_url))
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def fetch(settings, client: httpx.Client | None = None, path: str = PULL_PATH) -> dict:
    own = client is None
    http = client or httpx.Client(timeout=10, follow_redirects=False)
    try:
        response = http.get(pull_url(settings.control_agent_url, path),
                            headers={"X-Control-Agent-Key": secret_value(settings.control_agent_key)})
    except httpx.HTTPError:
        raise Rejected("unreachable") from None
    finally:
        if own:
            http.close()
    if response.status_code != 200:
        raise Rejected(f"refused_{response.status_code}")
    try:
        body = response.json()
    except ValueError:
        raise Rejected("malformed") from None
    if not isinstance(body, dict):
        raise Rejected("malformed")
    return body


def verify(settings, body: dict, at: datetime, service: str | None = None) -> dict:
    """The snapshot, once its signature, service and clock are right; Rejected otherwise. `service` is the one the
    snapshot must name: this deployment's profile, or "demo" for the demo's keys."""
    try:
        public = Ed25519PublicKey.from_public_bytes(base64.b64decode(settings.control_public_key, validate=True))
    except (ValueError, binascii.Error):
        raise Rejected("no_public_key") from None
    text, signature = body.get("payload"), body.get("signature")
    if not isinstance(text, str) or not isinstance(signature, str):
        raise Rejected("malformed")
    try:
        public.verify(base64.b64decode(signature, validate=True), text.encode())
    except (InvalidSignature, ValueError, binascii.Error):
        raise Rejected("bad_signature") from None
    try:
        payload = json.loads(text)
        issued = datetime.fromisoformat(payload["issued_at"])
        if payload.get("format") != 2 or not isinstance(payload["version"], int) or not isinstance(payload["epoch"], str):
            raise ValueError("format")
    except (ValueError, KeyError, TypeError):
        raise Rejected("malformed") from None
    if payload.get("service") != (service or settings.product_profile):
        raise Rejected("wrong_service")
    if issued.tzinfo is None or abs((at - issued).total_seconds()) > CLOCK_SECONDS:
        raise Rejected("clock")
    return payload


def _moment(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def apply(sessions, payload: dict, body: dict, at: datetime) -> str:
    """Write a verified snapshot in one transaction: "applied", "unchanged" when its version is the current one, or
    "epoch_changed" when Control's database was restored (a new epoch may carry a lower version; it is audited)."""
    service = payload["service"]
    with sessions.begin() as db:
        stored = db.get(PlatformSetting, SETTING)
        previous = (stored.value or {}) if stored is not None else {}
        current = int(previous.get("version", -1))
        renewed = stored is not None and previous.get("epoch") != payload["epoch"]
        if payload["version"] < current and not renewed:
            raise Rejected("old_version")
        record = {"version": payload["version"], "epoch": payload["epoch"], "issued_at": payload["issued_at"],
                  "verified_at": at.isoformat(), "service": service, "payload": body["payload"],
                  "signature": body["signature"]}
        if stored is None:
            db.add(PlatformSetting(key=SETTING, value=record, updated_by=FROM_CONTROL))
        else:
            stored.value, stored.updated_by = record, FROM_CONTROL
        if payload["version"] == current and not renewed:
            return "unchanged"
        if renewed:
            db.add(AuditLog(tenant_id=FROM_CONTROL, user_id=FROM_CONTROL, action="epoch_changed",
                            object_type="entitlements", object_id=payload["epoch"][:64],
                            detail={"previous_epoch": previous.get("epoch"), "previous_version": current,
                                    "version": payload["version"]}))
        suspended_orgs = {o["tenant_id"] for o in payload["organizations"] if o["status"] != "active"}
        for org in payload["organizations"]:
            tenant = db.get(Tenant, org["tenant_id"])
            if tenant is None:
                db.add(Tenant(id=org["tenant_id"], name=org["name"], kind=org["kind"]))
            else:
                tenant.name, tenant.kind = org["name"], org["kind"]
        db.flush()
        listed = set()
        for s in payload["subscriptions"]:
            tenant_id = s["tenant_id"]
            listed.add(tenant_id)
            stopped = s["status"] in SUSPENDED or tenant_id in suspended_orgs
            row = db.scalar(select(Subscription).where(Subscription.tenant_id == tenant_id,
                                                       Subscription.service == service))
            if row is None:
                row = Subscription(tenant_id=tenant_id, service=service)
                db.add(row)
            row.plan = "trial" if s["status"] == "trial" else s["plan"]
            row.starts_on, row.ends_on = date.fromisoformat(s["starts_on"]), date.fromisoformat(s["ends_on"])
            row.grace_days, row.seats, row.sites_limit = s["grace_days"], s["seats"], s["sites_limit"]
            row.suspended_at = (row.suspended_at or at) if stopped else None
            row.updated_by = FROM_CONTROL
            plan = db.get(UsagePlan, (tenant_id, service))
            if plan is None:
                plan = UsagePlan(tenant_id=tenant_id, service=service)
                db.add(plan)
            plan.per_minute, plan.monthly_limit, plan.max_lines = s["per_minute"], s["monthly_limit"], s["max_lines"]
            plan.provider_id, plan.enabled, plan.updated_by = s["provider_id"], not stopped, FROM_CONTROL
        # an organization Control no longer lists for this service loses it here too
        for row in db.scalars(select(Subscription).where(Subscription.service == service,
                                                         Subscription.tenant_id.not_in(listed))):
            row.suspended_at, row.updated_by = row.suspended_at or at, FROM_CONTROL
        for plan in db.scalars(select(UsagePlan).where(UsagePlan.service == service,
                                                       UsagePlan.tenant_id.not_in(listed))):
            plan.enabled, plan.updated_by = False, FROM_CONTROL
        hashes = set()
        for k in payload["keys"]:
            hashes.add(k["sha256"])
            row = db.scalar(select(ApiKey).where(ApiKey.key_hash == k["sha256"]))
            if row is None:
                row = ApiKey(tenant_id=k["tenant_id"], key_hash=k["sha256"], created_by=FROM_CONTROL)
                db.add(row)
            if row.created_by != FROM_CONTROL or row.tenant_id != k["tenant_id"]:
                continue  # a hash that is not Control's key for this organization never changes owner
            row.name, row.prefix, row.role = k["name"][:100], k["prefix"][:16], k["role"]
            row.services, row.provider_id, row.expires_at = [service], k["provider_id"], _moment(k["expires_at"])
            # a revocation never comes undone: Control's, or the operator's on this deployment
            row.revoked_at = row.revoked_at or _moment(k["revoked_at"])
        for row in db.scalars(select(ApiKey).where(ApiKey.created_by == FROM_CONTROL, ApiKey.revoked_at.is_(None))):
            if row.key_hash not in hashes and service in (row.services or []):
                row.revoked_at = at
        return "epoch_changed" if renewed else "applied"


def sync_once(settings, sessions, client: httpx.Client | None = None) -> str:
    """Fetch, verify and apply; the outcome as a code ("applied", "unchanged" or a rejection reason)."""
    if settings.product_profile not in SERVICE_PROFILES:
        return "not_applicable"
    if not settings.control_agent_url or not secret_value(settings.control_agent_key):
        return "not_configured"
    at = datetime.now(UTC)
    try:
        body = fetch(settings, client)
        return apply(sessions, verify(settings, body, at), body, at)
    except Rejected as rejected:
        log.warning("entitlements not applied: %s", rejected.reason)
        return rejected.reason


def refuse_if_managed(settings) -> None:
    """A single-service deployment that pulls from Control takes its organizations, subscriptions and plans from
    there: the owner console may not change them locally (409 `managed_by_control`). The suite is unchanged."""
    if settings.product_profile in SERVICE_PROFILES and settings.control_agent_url:
        from rcm.platform.errors import ApiError

        raise ApiError(409, "managed_by_control", "This service's organizations and subscriptions are set in Teriaq Control")


def stale(settings, sessions, at: datetime | None = None) -> bool:
    """True when this deployment must fail closed: prod, a service profile, no valid snapshot within the grace."""
    if settings.env != "prod" or settings.product_profile not in SERVICE_PROFILES:
        return False
    at = at or datetime.now(UTC)
    with sessions() as db:
        stored = db.get(PlatformSetting, SETTING)
    verified = (stored.value or {}).get("verified_at") if stored is not None else None
    return verified is None or at - datetime.fromisoformat(verified) > timedelta(hours=settings.entitlement_grace_hours)
