"""The demo deployment pulls its demo keys from Control, signed, and enforces them locally.

The owner issues and revokes demo keys in Control (rcm.control.demo_keys). The demo, the `suite` profile with a demo
tenant, fetches the list every RCM_ENTITLEMENT_SYNC_SECONDS from /v1/control/demo-keys with the agent key it reports
with. Nothing is applied unless the Ed25519 signature verifies with RCM_CONTROL_PUBLIC_KEY, the snapshot names the
service "demo", it was issued within 300 s of now and its version is not older than the one applied (a new epoch, made
after a restore of Control, may carry a lower one and is audited). A valid snapshot is applied in one transaction to
`demo_invites`; a rejected one changes nothing and is logged by its reason code only.

Keys arrive as SHA-256 hashes, never keys: the demo checks the key a visitor types against the same hash
(rcm.api.demo_invites). A key Control no longer lists is revoked here, and a revocation made on this deployment stays
whatever a later snapshot says. Keys made on the demo before this existed are not Control's and are left alone: they work
until they expire. While the demo pulls, its own routes to issue and revoke keys answer 409 `managed_by_control`.
The pull runs in the API process (rcm.api.app), because the demo has no maintenance worker.
"""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime

import httpx
from sqlalchemy import select

from rcm.config.settings import secret_value
from rcm.db.models import AuditLog, DemoInvite, PlatformSetting
from rcm.platform.errors import ApiError
from rcm.platform.operations import entitlements
from rcm.platform.operations.entitlements import FROM_CONTROL, Rejected

log = logging.getLogger(__name__)

SETTING = "control_demo_keys"
PULL_PATH = "/v1/control/demo-keys"
SERVICE = "demo"  # what the snapshot names, so no service's entitlements can pass for it


def pulls(settings) -> bool:
    """True when this deployment takes its demo keys from Control: the suite profile with a demo tenant, and the
    Control address, agent key and public key all set. Anything missing keeps today's local keys."""
    return bool(settings.product_profile == "suite" and settings.demo_tenant and settings.control_agent_url
                and secret_value(settings.control_agent_key) and settings.control_public_key)


def refuse_if_managed(settings) -> None:
    """While the demo pulls its keys, the owner issues and revokes them in Control (409 `managed_by_control`)."""
    if pulls(settings):
        raise ApiError(409, "managed_by_control", "Demo keys are issued and revoked in Teriaq Control")


def _moment(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _key(entry: dict) -> dict:
    """One listed key, checked: a malformed snapshot is refused whole, whatever its signature."""
    digest = entry["sha256"]
    if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("sha256")
    expires = _moment(entry["expires_at"])
    if expires is None or expires.tzinfo is None:
        raise ValueError("expires_at")
    return {"sha256": digest, "name": str(entry["name"])[:100], "organization": str(entry["organization"])[:150],
            "email": str(entry["email"])[:200], "prefix": str(entry["prefix"])[:16], "expires_at": expires,
            "revoked_at": _moment(entry["revoked_at"])}


def apply(sessions, settings, payload: dict, at: datetime) -> str:
    """Write a verified snapshot in one transaction: "applied", "unchanged" when its version is the current one, or
    "epoch_changed" when Control's database was restored (audited)."""
    try:
        listed = [_key(k) for k in payload["keys"]]
    except (KeyError, TypeError, ValueError):
        raise Rejected("malformed") from None
    tenant = settings.platform_tenant  # the organization whose admins see the keys in the demo's console
    with sessions.begin() as db:
        stored = db.get(PlatformSetting, SETTING)
        previous = (stored.value or {}) if stored is not None else {}
        current = int(previous.get("version", -1))
        renewed = stored is not None and previous.get("epoch") != payload["epoch"]
        if payload["version"] < current and not renewed:
            raise Rejected("old_version")
        record = {"version": payload["version"], "epoch": payload["epoch"], "issued_at": payload["issued_at"],
                  "verified_at": at.isoformat(), "service": SERVICE}
        if stored is None:
            db.add(PlatformSetting(key=SETTING, value=record, updated_by=FROM_CONTROL))
        else:
            stored.value, stored.updated_by = record, FROM_CONTROL
        if payload["version"] == current and not renewed:
            return "unchanged"
        if renewed:
            db.add(AuditLog(tenant_id=FROM_CONTROL, user_id=FROM_CONTROL, action="epoch_changed",
                            object_type="demo_keys", object_id=payload["epoch"][:64],
                            detail={"previous_epoch": previous.get("epoch"), "previous_version": current,
                                    "version": payload["version"]}))
        hashes: set[str] = set()
        for k in listed:
            hashes.add(k["sha256"])
            row = db.scalar(select(DemoInvite).where(DemoInvite.key_hash == k["sha256"]))
            if row is None:
                row = DemoInvite(tenant_id=tenant, name=k["name"], organization=k["organization"], email=k["email"],
                                 prefix=k["prefix"], key_hash=k["sha256"], expires_at=k["expires_at"],
                                 created_by=FROM_CONTROL)
                db.add(row)
                db.flush()
                db.add(AuditLog(tenant_id=tenant, user_id=FROM_CONTROL, action="demo_key_created",
                                object_type="demo_invite", object_id=str(row.id)))
            elif row.created_by != FROM_CONTROL:
                continue  # a hash that is not Control's key never changes owner
            else:
                row.name, row.organization, row.email = k["name"], k["organization"], k["email"]
                row.prefix, row.expires_at = k["prefix"], k["expires_at"]
            # a revocation never comes undone: Control's, or the one made on this deployment
            if row.revoked_at is None and k["revoked_at"] is not None:
                row.revoked_at = k["revoked_at"]
                db.add(AuditLog(tenant_id=tenant, user_id=FROM_CONTROL, action="demo_key_revoked",
                                object_type="demo_invite", object_id=str(row.id)))
        # a key Control no longer lists is not valid here either
        for row in db.scalars(select(DemoInvite).where(DemoInvite.created_by == FROM_CONTROL,
                                                       DemoInvite.revoked_at.is_(None))):
            if row.key_hash not in hashes:
                row.revoked_at = at
                db.add(AuditLog(tenant_id=tenant, user_id=FROM_CONTROL, action="demo_key_revoked",
                                object_type="demo_invite", object_id=str(row.id)))
        return "epoch_changed" if renewed else "applied"


def sync_once(settings, sessions, client: httpx.Client | None = None) -> str:
    """Fetch, verify and apply; the outcome as a code ("applied", "unchanged" or a rejection reason)."""
    if not pulls(settings):
        return "not_applicable"
    at = datetime.now(UTC)
    try:
        body = entitlements.fetch(settings, client, PULL_PATH)
        payload = entitlements.verify(settings, body, at, SERVICE)
        if payload.get("kind") != "demo_keys":
            raise Rejected("malformed")
        return apply(sessions, settings, payload, at)
    except Rejected as rejected:
        log.warning("demo keys not applied: %s", rejected.reason)
        return rejected.reason


def run(settings, sessions, stop: threading.Event, client: httpx.Client | None = None) -> None:
    """The pull loop of the API process: once at start, then every RCM_ENTITLEMENT_SYNC_SECONDS until `stop`."""
    while not stop.is_set():
        try:
            log.info("demo keys: %s", sync_once(settings, sessions, client))
        except Exception as exc:  # a failed pull never stops the demo; the keys already here keep their state
            log.error("demo key sync failure: %s", type(exc).__name__)
        stop.wait(settings.entitlement_sync_seconds)
