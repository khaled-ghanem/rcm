"""Batch worker: takes queued Excel/CSV batches from the database and scores them.

Run it with `make worker` (or `python -m rcm.worker.run`) and set RCM_BATCH_MODE=queue on the API so
uploads are left for it. With RCM_BATCH_MODE=inline (the default) the API processes uploads itself
and this worker is not needed. Several workers can run, but a batch must not be claimed twice, so
the claim below is a single conditional UPDATE.
"""

from __future__ import annotations

import argparse
import signal
import time
from datetime import timedelta
from pathlib import Path

from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from rcm.batch.jobs import next_queued_batch_id, requeue_stale, run_batch
from rcm.config import Settings, get_settings
from rcm.config.settings import secret_value
from rcm.db.member_history import member_history
from rcm.db.models import Batch
from rcm.db.review import record_unseen
from rcm.db.session import create_schema, make_engine, make_session_factory, schema_profile
from rcm.localize.factory import make_localizer
from rcm.localize.translator import NameLocalizer
from rcm.logging import configure_logging, get_logger
from rcm.models.registry import Registry
from rcm.models.service import ScoringService
from rcm.outcomes.ingest import AnswerNames, load_names
from rcm.rules.store import RuleStore, seeds_from_yaml
from rcm.services.s3_storage import configure as configure_store
from rcm.world.kb import pa_thresholds

log = get_logger("worker")


def claim(sessions: sessionmaker[Session], batch_id: str) -> bool:
    """Mark a queued batch as claimed. False when another worker got it first."""
    with sessions() as db:
        result = db.execute(update(Batch).where(Batch.id == batch_id, Batch.status == "queued").values(status="claimed"))
        db.commit()
        return getattr(result, "rowcount", 0) == 1  # an UPDATE's CursorResult


def process_one(
    sessions: sessionmaker[Session], service: ScoringService | None, work_dir: Path,
    localizer: NameLocalizer | None = None, names: AnswerNames | None = None,
) -> bool:
    """Process the oldest queued batch. Returns True when a batch was handled."""
    batch_id = next_queued_batch_id(sessions)
    if batch_id is None or not claim(sessions, batch_id):
        return False
    log.info("processing batch %s", batch_id)
    run_batch(batch_id, sessions, service, work_dir, localizer=localizer, names=names)
    return True


def build_service(settings: Settings, sessions: sessionmaker[Session]) -> ScoringService:
    """The same service as the API's, with the same per-tenant rules (both read them from the shared database)."""
    rules = settings.rules_dir / "rules.yaml"
    rules_path = str(rules) if rules.exists() else None
    store = RuleStore(sessions, seeds_from_yaml(rules_path))
    return ScoringService(
        Registry(settings.registry_dir), rules_path, outlier_cut_boost=settings.outlier_cut_boost,
        novelty_sink=lambda tenant, counts: record_unseen(sessions, tenant, counts), rule_source=store.active_ruleset,
        threshold_source=lambda tenant: pa_thresholds(sessions, tenant),  # the payers' PA thresholds, as in the API
        member_history=member_history(settings, sessions),
        tenant_models_max=settings.tenant_models_max,
    )


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="process the queue until it is empty, then exit")
    args = ap.parse_args(argv)
    configure_logging(settings.log_level, settings.log_json)
    engine = make_engine(secret_value(settings.database_url))
    create_schema(engine, profile=schema_profile(settings))
    sessions = make_session_factory(engine)
    configure_store(settings)  # the batch files the API wrote are in S3 when a bucket is set
    # Only the suite and prior_auth load the prediction model; an Insights worker reads answer files without it.
    service = build_service(settings, sessions) if settings.product_profile in {"suite", "prior_auth"} else None
    work_dir = settings.data_dir / "batches"
    localizer = make_localizer(settings, sessions)
    names = load_names(settings.registry_dir) if service is None else None  # Insights: the served model's names
    stopping = False

    def _stop(*_: object) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    requeued = requeue_stale(sessions, timedelta(minutes=settings.worker_stale_minutes))
    if requeued:
        log.warning("requeued %d stale batches", requeued)
    while not stopping:
        if process_one(sessions, service, work_dir, localizer, names):
            continue
        if args.once:
            break
        time.sleep(settings.worker_poll_seconds)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
