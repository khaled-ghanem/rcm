"""Batch job lifecycle on top of the database. The runner is pluggable: in-process now, a queue later."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from rcm.batch.excel import UploadError, process_file
from rcm.batch.report import report_paths
from rcm.batch.storage import fetch_file, mirror_file, remove_file
from rcm.db.aliases import load_aliases
from rcm.db.models import Batch
from rcm.localize.translator import NameLocalizer
from rcm.logging import get_logger
from rcm.models.service import ScoringService
from rcm.outcomes.ingest import AnswerNames, outcome_paths, process_adjudicated

log = get_logger(__name__)


class JobRunner(Protocol):
    def submit(self, batch_id: str) -> None: ...


def suffix_for(filename: str | None) -> str:
    return ".csv" if (filename or "").lower().endswith(".csv") else ".xlsx"


def run_batch(
    batch_id: str,
    sessions: sessionmaker[Session],
    service: ScoringService | None,
    work_dir: Path,
    suffix: str | None = None,
    lang: str | None = None,
    localizer: NameLocalizer | None = None,
    names: AnswerNames | None = None,
) -> None:
    """Idempotent: a batch already done or cancelled is left alone. `suffix` and `lang` default to the stored ones.

    The upload is deleted when the batch ends, done or failed; a batch that dies while running keeps it for the requeue.
    """
    with sessions() as db:
        batch = db.get(Batch, batch_id)
        if batch is None or batch.status in ("done", "cancelled"):
            return
        batch.status, batch.started_at = "running", datetime.now(UTC)
        if service is not None:  # an Insights deployment reads answer files without the prediction model
            batch.model_version = service.model_info.version
            batch.rules_version = service.rules_for(batch.tenant_id).version
        db.commit()
        suffix = suffix or suffix_for(batch.filename)
        lang = lang or batch.lang
        source = work_dir / f"{batch_id}.input{suffix}"
        target = work_dir / f"{batch_id}_result.xlsx"
        fetch_file(source)  # uploaded on another machine: in S3
        try:
            aliases = load_aliases(db, batch.tenant_id)
            localize = localizer.map if localizer is not None else None
            if batch.kind == "adjudicated":
                summary_path, outcomes_path = outcome_paths(work_dir, batch_id)
                counts = process_adjudicated(service, source, summary_path, outcomes_path, batch_id, batch.tenant_id, aliases,
                                             localize, names)
                batch.status = "done"
            else:
                if service is None:  # a prior-authorization file always needs the model
                    raise UploadError("The prediction model is not loaded")
                summary_path, lines_path = report_paths(work_dir, batch_id)
                counts = process_file(service, source, target, lang, batch.tenant_id, aliases,
                                      report=(batch_id, summary_path, lines_path), localize=localize)
                batch.status, batch.result_path = "done", str(target)
            batch.rows_total = batch.rows_done = counts["rows"]
        except UploadError as exc:
            batch.status, batch.error_message = "failed", str(exc)[:500]
        except Exception as exc:
            log.error("batch failed: %s", type(exc).__name__)
            batch.status, batch.error_message = "failed", "Processing failed"
        for output in (target, *report_paths(work_dir, batch_id), *outcome_paths(work_dir, batch_id)):
            mirror_file(output)  # with S3, every result is there before the batch says done
        batch.finished_at = datetime.now(UTC)
        db.commit()
        remove_file(source)  # the upload may hold patient data and nothing reads it once the batch ended


def next_queued_batch_id(sessions: sessionmaker[Session]) -> str | None:
    """Oldest queued batch, or None."""
    with sessions() as db:
        return db.scalar(select(Batch.id).where(Batch.status == "queued").order_by(Batch.created_at).limit(1))


def requeue_stale(sessions: sessionmaker[Session], older_than: timedelta) -> int:
    """Put batches that have been 'running' for too long (a worker died) back in the queue."""
    cutoff = datetime.now(UTC) - older_than
    with sessions() as db:
        stale = db.scalars(select(Batch).where(Batch.status == "running")).all()
        count = 0
        for batch in stale:
            started = batch.started_at
            if started is not None and started.tzinfo is None:
                started = started.replace(tzinfo=UTC)
            if started is not None and started < cutoff:
                batch.status = "queued"
                count += 1
        db.commit()
    return count
