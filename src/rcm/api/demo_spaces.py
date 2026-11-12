"""Demo keys' small helpers (their hashes, their state) and their own trial space (see rcm.api.demo_trials for the whole feature).

Kept apart from demo_trials, which reads and writes the file store: sign-in (rcm.api.auth_routes) needs only these,
and Control imports sign-in, so this module imports nothing beyond the database models.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from rcm.db.models import DemoInvite, Tenant
from rcm.platform.hashing import hash_identifier

PREFIX = "trial-"


def trial_tenant(invite_id: int) -> str:
    return f"{PREFIX}{invite_id}"


def is_trial(tenant_id: str | None) -> bool:
    return tenant_id is not None and tenant_id.startswith(PREFIX) and tenant_id[len(PREFIX):].isdigit()


def invite_of(tenant_id: str) -> int:
    return int(tenant_id[len(PREFIX):])


def ensure_trial(db, invite: DemoInvite) -> str:
    """The key's own trial tenant, made on first use: no subscriptions (every service, as the demo), no world."""
    tenant_id = trial_tenant(invite.id)
    if db.get(Tenant, tenant_id) is None:
        label = " · ".join(p for p in (invite.name, invite.organization) if p)
        db.add(Tenant(id=tenant_id, name=f"Trial: {label}"[:200], kind="trial", config_json={}))
    return tenant_id


def invite_hash(key: str, secret: str) -> str:
    return hash_identifier(key.strip(), f"{secret}:demo-key")


def invite_hashes(key: str, secret: str) -> tuple[str, str]:
    """What a typed key may be stored as: the deployment's HMAC (a key made here) or its SHA-256 (made in Control)."""
    return invite_hash(key, secret), hashlib.sha256(key.strip().encode()).hexdigest()


def _aware(at: datetime) -> datetime:
    return at if at.tzinfo else at.replace(tzinfo=UTC)  # SQLite gives naive datetimes back


def invite_state(row: DemoInvite, now: datetime | None = None) -> str:
    if row.revoked_at is not None:
        return "revoked"
    return "expired" if _aware(row.expires_at) <= (now or datetime.now(UTC)) else "active"
