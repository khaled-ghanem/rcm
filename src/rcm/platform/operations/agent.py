"""An outbound-only deployment agent reports bounded operational aggregates, never patient rows or raw logs."""

from __future__ import annotations

import os
import shutil
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from sqlalchemy import func, select
from sqlalchemy.engine import make_url

from rcm.config.settings import secret_value
from rcm.db.models import Subscription, Tenant, UserAccount
from rcm.db.world_models import Claim, RecoveryPackage
from rcm.platform.metering.models import UsageBucket, UsageOperation, UsagePlan
from rcm.platform.metering.service import utc
from rcm.platform.operations.models import ActivationEvent, BackupRun, RequestMetric
from rcm.platform.operations.report import Heartbeat
from rcm.platform.privacy.models import PrivacyRequest
from rcm.platform.sandbox import is_sandbox
from rcm.subscriptions.access import state_of


def safe_endpoint(url: str, *, allow_local: bool = True) -> str:
    parsed = urlsplit(url)
    if not parsed.hostname or "\n" in url or "\r" in url or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Endpoint credentials and query strings are not allowed")
    if parsed.scheme != "https" and not (allow_local and parsed.scheme == "http"
                                        and parsed.hostname in {"localhost", "127.0.0.1", "::1", "api", "control-api"}):
        raise ValueError("Use HTTPS for external operational endpoints")
    return url


def _cpu() -> float | None:
    def sample():
        parts = [int(x) for x in Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]
        return sum(parts), parts[3] + parts[4]
    try:
        total1, idle1 = sample()
        time.sleep(.1)
        total2, idle2 = sample()
        return round(max(0, min(100, 100 * (1 - (idle2 - idle1) / max(1, total2 - total1)))), 1)
    except (OSError, ValueError, IndexError):
        return None


def _memory() -> float | None:
    try:
        values = {line.split(":")[0]: int(line.split()[1]) for line in Path("/proc/meminfo").read_text().splitlines()}
        return round(100 * (1 - values["MemAvailable"] / values["MemTotal"]), 1)
    except (OSError, ValueError, KeyError):
        return None


def backup_report(db) -> dict:
    latest = db.scalar(select(BackupRun).order_by(BackupRun.started_at.desc()).limit(1))
    success = db.scalar(select(BackupRun).where(BackupRun.state == "completed").order_by(BackupRun.finished_at.desc()).limit(1))
    restored = db.scalar(select(func.max(BackupRun.restored_at)))
    return {"state": latest.state if latest else "never",
            "last_success": utc(success.finished_at).isoformat() if success and success.finished_at else None,
            "last_restore_verified": utc(restored).isoformat() if restored else None,
            "replica_copies": success.replica_copies if success else 0, "size_bytes": success.size_bytes if success else 0}


def collect(settings, sessions, client=None) -> dict:
    at = datetime.now(UTC)
    period = at.strftime("%Y-%m")
    disk = shutil.disk_usage(settings.data_dir)
    database = {"reachable": False, "size_bytes": 0, "claims": 0, "packages": 0, "users": 0}
    try:
        with sessions() as db:
            db.execute(select(1))
            database.update(reachable=True, users=db.scalar(select(func.count()).select_from(UserAccount)) or 0)
            if settings.product_profile != "control":
                database.update(claims=db.scalar(select(func.count()).select_from(Claim)) or 0,
                                packages=db.scalar(select(func.count()).select_from(RecoveryPackage)) or 0)
    except Exception:
        pass  # an unavailable database is a reportable state, not a forged healthy result
    url = make_url(secret_value(settings.database_url))
    if url.drivername.startswith("sqlite") and url.database and Path(url.database).is_file():
        database["size_bytes"] = Path(url.database).stat().st_size
    api_ready = False
    own = client is None
    http = client or httpx.Client(timeout=5, follow_redirects=False)
    try:
        response = http.get(safe_endpoint(settings.operations_api_url))
        api_ready = response.status_code == 200 and response.json().get("status") == "ready"
    except (httpx.HTTPError, ValueError):
        pass
    finally:
        if own:
            http.close()
    customers, backup, count, errors, maximum, stuck = [], {"state": "never"}, 0, 0, 0, 0
    if database["reachable"]:
        with sessions() as db:
            backup = backup_report(db)
            window = (at - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M")
            count = db.scalar(select(func.sum(RequestMetric.requests)).where(RequestMetric.minute >= window)) or 0
            errors = db.scalar(select(func.sum(RequestMetric.requests)).where(RequestMetric.minute >= window,
                                                                                RequestMetric.status >= 500)) or 0
            maximum = db.scalar(select(func.max(RequestMetric.max_ms)).where(RequestMetric.minute >= window)) or 0
            if settings.product_profile != "control":
                stuck = db.scalar(select(func.count()).select_from(UsageOperation).where(UsageOperation.state == "running",
                    UsageOperation.started_at < at - timedelta(minutes=15))) or 0
            tenants = [] if settings.product_profile == "control" else db.scalars(select(Tenant).order_by(Tenant.id))
            for tenant in tenants:
                if tenant.id in {settings.platform_tenant, settings.demo_tenant} or is_sandbox(db, tenant.id):
                    continue
                subscriptions = db.scalars(select(Subscription).where(Subscription.tenant_id == tenant.id)).all()
                previous = at.replace(day=1) - timedelta(days=32)
                usage = db.scalars(select(UsageBucket).where(UsageBucket.tenant_id == tenant.id,
                                                           UsageBucket.period <= period, UsageBucket.period >= previous.strftime("%Y-%m"))).all()
                plans = {p.service: p for p in db.scalars(select(UsagePlan).where(UsagePlan.tenant_id == tenant.id))}
                activation = db.scalars(select(ActivationEvent).where(ActivationEvent.tenant_id == tenant.id)).all()
                customers.append({"tenant_id": tenant.id, "name": tenant.name, "kind": tenant.kind,
                    "members": db.scalar(select(func.count()).select_from(UserAccount).where(
                        UserAccount.tenant_id == tenant.id, UserAccount.active.is_(True))) or 0,
                    "subscriptions": [{"service": s.service, "state": state_of(s, at.date()).state,
                                       "ends_on": s.ends_on.isoformat(), "seats": s.seats} for s in subscriptions],
                    "usage": [{"period": u.period, "service": u.service, "used": u.used, "reserved": u.reserved,
                        "completed_requests": u.completed_requests, "overage": u.overage or 0,
                        "monthly_limit": plans[u.service].monthly_limit if u.service in plans and u.period == period else None} for u in usage],
                    "privacy": {"open": db.scalar(select(func.count()).select_from(PrivacyRequest).where(
                        PrivacyRequest.tenant_id == tenant.id, PrivacyRequest.state != "completed")) or 0,
                        "overdue": db.scalar(select(func.count()).select_from(PrivacyRequest).where(
                            PrivacyRequest.tenant_id == tenant.id, PrivacyRequest.state != "completed",
                            PrivacyRequest.due_on < at.date())) or 0,
                        "completed": db.scalar(select(func.count()).select_from(PrivacyRequest).where(
                            PrivacyRequest.tenant_id == tenant.id, PrivacyRequest.state == "completed")) or 0},
                    "activation": [{"service": a.service, "event": a.event,
                        "occurred_at": utc(a.occurred_at).isoformat()} for a in activation]})
    report = {"event_id": str(uuid.uuid4()), "observed_at": at.isoformat(), "api_ready": api_ready,
        "release": os.environ.get("RCM_RELEASE", "unversioned")[:64], "period": period,
        "host": {"cpu_percent": _cpu(), "memory_percent": _memory(),
                 "disk_percent": round(100 * disk.used / disk.total, 1), "disk_free_bytes": disk.free},
        "database": database, "backup": backup, "requests": count, "errors": errors,
        "max_latency_ms": maximum, "stale_reservations": stuck, "customers": customers}
    return Heartbeat.model_validate(report).model_dump(mode="json")


def send(settings, payload: dict, client=None) -> bool:
    if not settings.control_agent_url or not secret_value(settings.control_agent_key):
        return False
    own = client is None
    http = client or httpx.Client(timeout=10, follow_redirects=False)
    try:
        response = http.post(safe_endpoint(settings.control_agent_url), json=payload,
                             headers={"X-Control-Agent-Key": secret_value(settings.control_agent_key)})
        response.raise_for_status()
        return bool(response.json().get("accepted"))
    finally:
        if own:
            http.close()
