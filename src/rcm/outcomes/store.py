"""All of a tenant's adjudicated files as one table, so Intelligence and Recovery see the whole history, not one upload."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from rcm.admin import branches
from rcm.batch.storage import fetch_file
from rcm.db.models import Batch
from rcm.outcomes.ingest import outcome_paths

DEDUPE_COLUMNS = ["request_key", "service_code", "service_name"]


def batch_files(db: Session, tenant_id: str, work_dir: Path, batch_ids: Sequence[str] | None = None,
                sites: frozenset[int] | None = None) -> tuple[tuple[str, str, int], ...]:
    """(batch id, outcomes file, modification time) of every finished adjudicated batch of the tenant, oldest first.
    The tuple is hashable, so it also works as the cache key of everything computed from those files."""
    query = select(Batch).where(Batch.tenant_id == tenant_id, Batch.kind == "adjudicated", Batch.status == "done")
    if sites is not None:  # a branch's own answers (rcm.admin.branches)
        query = query.where(branches.clause(Batch.site_id, sites))
    if batch_ids is not None:
        query = query.where(Batch.id.in_(list(batch_ids)))
    files = []
    for batch in db.scalars(query.order_by(Batch.created_at)).all():
        _, path = outcome_paths(work_dir, batch.id)
        if fetch_file(path):  # with S3, the worker's copy
            files.append((batch.id, str(path), path.stat().st_mtime_ns))
    return tuple(files)


def combine(files: Sequence[tuple[str, str, int]]) -> pd.DataFrame:
    """The files as one table with a `batch_id` column. The same line in two files (a month uploaded twice, or a later
    export with a newer answer) counts once, from the newest file."""
    frames = []
    for batch_id, path, _ in files:
        frame = pd.read_parquet(path)
        frame.insert(0, "batch_id", batch_id)
        frames.append(frame)
    if not frames:
        return pd.DataFrame()
    return dedupe_lines(pd.concat(frames, ignore_index=True))


def load_outcomes(db: Session, tenant_id: str, work_dir: Path, batch_ids: Sequence[str] | None = None) -> pd.DataFrame:
    return combine(batch_files(db, tenant_id, work_dir, batch_ids))


def dedupe_lines(outcomes: pd.DataFrame) -> pd.DataFrame:
    keyed = outcomes["request_key"].fillna("").astype(str).str.strip().ne("")
    newest = outcomes[keyed].drop_duplicates(subset=DEDUPE_COLUMNS, keep="last")
    return pd.concat([newest, outcomes[~keyed]]).sort_index().reset_index(drop=True)
