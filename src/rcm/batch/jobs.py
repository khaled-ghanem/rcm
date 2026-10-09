"""Batch job lifecycle on top of the database. The runner is pluggable: in-process now, a queue later."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from sqlalchemy.orm import Session, sessionmaker

from rcm.batch.excel import UploadError, process_file
from rcm.db.models import Batch
from rcm.logging import get_logger
from rcm.models.service import ScoringService

log = get_logger(__name__)


class JobRunner(Protocol):
    def submit(self, batch_id: str) -> None: ...


def run_batch(
    batch_id: str, sessions: sessionmaker[Session], service: ScoringService, work_dir: Path, suffix: str = ".xlsx"
) -> None:
    """Idempotent: a batch already done or cancelled is left alone."""
    with sessions() as db:
        batch = db.get(Batch, batch_id)
        if batch is None or batch.status in ("done", "cancelled"):
            return
        batch.status, batch.started_at = "running", datetime.now(UTC)
        batch.model_version, batch.rules_version = service.model_info.version, service.model_info.rules_version
        db.commit()
        source = work_dir / f"{batch_id}.input{suffix}"
        target = work_dir / f"{batch_id}_result.xlsx"
        try:
            counts = process_file(service, source, target)
            batch.rows_total = batch.rows_done = counts["rows"]
            batch.status, batch.result_path = "done", str(target)
        except UploadError as exc:
            batch.status, batch.error_message = "failed", str(exc)[:500]
        except Exception as exc:
            log.error("batch failed: %s", type(exc).__name__)
            batch.status, batch.error_message = "failed", "Processing failed"
        batch.finished_at = datetime.now(UTC)
        db.commit()
