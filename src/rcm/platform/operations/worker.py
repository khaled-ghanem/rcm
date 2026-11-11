"""Run deployment telemetry, daily encrypted backups and retention; the control worker also evaluates alerts.

Backup I/O runs on one background thread so large backups cannot silence the heartbeat. No shell command, SQL
console or remote execution channel is accepted from the control platform.
"""

from __future__ import annotations

import argparse
import logging
import signal
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

from sqlalchemy import create_engine, delete, event, select, update
from sqlalchemy.engine import make_url

from rcm.config import get_settings
from rcm.config.settings import SERVICE_PROFILES, secret_value
from rcm.db.session import create_schema, make_engine, make_session_factory, schema_profile
from rcm.platform.metering.models import UsageMinute, UsageOperation
from rcm.platform.metering.service import utc
from rcm.platform.operations.agent import collect, send
from rcm.platform.operations.backups import create_backup
from rcm.platform.operations.entitlements import sync_once
from rcm.platform.operations.models import BackupRun, RequestMetric

log = logging.getLogger(__name__)


def reporter_engine(url: str):
    """Open an existing SQLite database read-only, including if its container mount was misconfigured writable."""
    parsed = make_url(url)
    if not parsed.drivername.startswith("sqlite") or not parsed.database or parsed.database.startswith("file:"):
        raise ValueError("Read-only reporters require an existing SQLite file; use a dedicated read-only role otherwise")
    path = Path(parsed.database).expanduser().resolve(strict=True)
    readonly = parsed.set(database="file:" + quote(str(path), safe="/"), query={"mode": "ro", "uri": "true"})
    engine = create_engine(readonly, connect_args={"check_same_thread": False, "timeout": 15})

    @event.listens_for(engine, "connect")
    def readonly_connection(connection, _record):
        connection.execute("PRAGMA query_only=ON")
        connection.execute("PRAGMA busy_timeout=15000")

    return engine


def report_once(settings, sessions, client=None) -> dict:
    report = collect(settings, sessions, client)
    return {"reported": send(settings, report, client), "customers": len(report["customers"])}


def backup_due(sessions, settings, at: datetime | None = None) -> bool:
    at = at or datetime.now(UTC)
    with sessions() as db:
        latest = db.scalar(select(BackupRun).order_by(BackupRun.started_at.desc()).limit(1))
        success = db.scalar(select(BackupRun).where(BackupRun.state == "completed").order_by(BackupRun.finished_at.desc()).limit(1))
        if latest and (at - utc(latest.started_at)).total_seconds() < 1800:
            return False
        return success is None or (at - utc(success.finished_at or success.started_at)).total_seconds() >= settings.backup_interval_hours * 3600


def cleanup(sessions, settings, at: datetime | None = None) -> None:
    at = at or datetime.now(UTC)
    with sessions.begin() as db:
        if settings.product_profile != "control":
            db.execute(update(UsageOperation).where(UsageOperation.response_expires_at <= at).values(response_ciphertext=None))
            db.execute(delete(UsageMinute).where(UsageMinute.minute < (at - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M")))
        db.execute(delete(RequestMetric).where(RequestMetric.minute < (at - timedelta(days=14)).strftime("%Y-%m-%dT%H:%M")))
        completed = db.scalars(select(BackupRun).where(BackupRun.state == "completed").order_by(BackupRun.finished_at.desc())).all()
        # Never delete the newest completed backup, even if the scheduler has been stopped for weeks.
        failed = db.scalars(select(BackupRun).where(BackupRun.state == "failed")).all()
        for run in [*completed[1:], *failed]:
            if run.finished_at and (at - utc(run.finished_at)).days > settings.backup_keep_days and run.artifact_name:
                if "/" in run.artifact_name or "\\" in run.artifact_name:
                    continue
                (settings.backup_dir / run.artifact_name).unlink(missing_ok=True)
                (settings.backup_dir / (run.artifact_name + ".part")).unlink(missing_ok=True)
                if settings.backup_replica_dir:
                    (settings.backup_replica_dir / run.artifact_name).unlink(missing_ok=True)
                run.state = "expired"


@dataclass(frozen=True)
class ControlHooks:
    """What Control adds to its own maintenance process (rcm.control.worker): its settings, alert evaluation and the
    notification outbox. Passed in, so the kernel imports no Control module."""

    settings: Callable[[Any], Any]
    evaluate: Callable[[Any], None]
    deliver: Callable[[Any, str, Any], Any]


def tick(settings, sessions, client=None, control: ControlHooks | None = None) -> dict:
    if control is not None:
        with sessions.begin() as db:
            control.evaluate(db)
        notification = control.deliver(sessions, secret_value(settings.control_webhook_url), client)
        report = collect(settings, sessions, client)
        return {"notifications": notification, "reported": send(settings, report, client)}
    if not settings.operations_report:  # a separate read-only reporter sends this deployment's telemetry
        return {"reported": "off"}
    return report_once(settings, sessions, client)


def main(control: ControlHooks | None = None) -> None:
    """Every deployment's maintenance loop; Control's runs through rcm.control.worker, which passes `control`."""
    from rcm.services.s3_storage import configure

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--report-only", action="store_true", help="Read-only telemetry; no schema, backups or cleanup")
    args = parser.parse_args()
    settings = get_settings()
    if settings.product_profile == "control":
        if control is None:
            raise SystemExit("Control's maintenance runs as python -m rcm.control.worker")
        settings = control.settings(settings)
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    if args.report_only and (not settings.control_agent_url or not secret_value(settings.control_agent_key)):
        raise ValueError("Configure a dedicated deployment agent identity before starting a reporter")
    engine = reporter_engine(secret_value(settings.database_url)) if args.report_only else make_engine(secret_value(settings.database_url))
    if not args.report_only:
        create_schema(engine, scope="control" if settings.product_profile == "control" else "product",
                      profile=schema_profile(settings))
    sessions = make_session_factory(engine)
    stopped = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stopped.set())
    if args.report_only:
        while not stopped.is_set():
            try:
                log.info("reporter tick: %s", report_once(settings, sessions))
            except Exception as exc:
                log.error("reporter failure: %s", type(exc).__name__)
            if args.once:
                break
            stopped.wait(settings.operations_interval_seconds)
        engine.dispose()
        return
    store = configure(settings)
    # A single-service deployment pulls its entitlements on its own, usually shorter, clock than the heartbeat.
    pulls = settings.product_profile in SERVICE_PROFILES
    step = min(settings.operations_interval_seconds, settings.entitlement_sync_seconds) if pulls else \
        settings.operations_interval_seconds
    next_tick = next_pull = 0.0
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="encrypted-backup") as executor:
        job = None
        while not stopped.is_set():
            if pulls and time.monotonic() >= next_pull:
                next_pull = time.monotonic() + settings.entitlement_sync_seconds
                try:
                    log.info("entitlements: %s", sync_once(settings, sessions))
                except Exception as exc:
                    log.error("entitlement sync failure: %s", type(exc).__name__)
            if time.monotonic() < next_tick and not args.once:
                stopped.wait(step)
                continue
            next_tick = time.monotonic() + settings.operations_interval_seconds
            try:
                if job is not None and job.done():
                    job.result()
                    job = None
                if job is None and backup_due(sessions, settings):
                    job = executor.submit(create_backup, settings, sessions, store)
                result = tick(settings, sessions, control=control)
                if settings.product_profile != "control":
                    from rcm.platform.privacy.service import PrivacyService

                    privacy = PrivacyService(sessions, settings, store)
                    privacy.cleanup_exports()
                    privacy.retry_file_deletions()
                cleanup(sessions, settings)
                log.info("maintenance tick: %s", result)
            except Exception as exc:
                log.error("maintenance failure: %s", type(exc).__name__)
                if job is not None and job.done():
                    job = None
            if args.once:
                if job is not None:
                    job.result()
                break
            stopped.wait(step)


if __name__ == "__main__":
    main()
