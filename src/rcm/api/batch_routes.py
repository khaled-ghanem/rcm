"""Routes that read a finished batch: the history, the dashboard summary and the lines to act on."""

from __future__ import annotations

import json
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Literal

import pandas as pd
from fastapi import Depends, FastAPI, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from rcm.api.security import ApiError, User, require_role
from rcm.batch.report import FLAGGED_LIGHTS, LANGS, report_paths
from rcm.db.models import Batch
from rcm.jsonutil import json_safe

HISTORY_LIMIT = 20
MAX_PAGE_SIZE = 200
SORT_COLUMNS = {"amount": "amount", "p_cut": "p_cut", "payer": "payer", "service": "service_name", "department": "department"}
SEARCH_COLUMNS = ("service_name", "service_code", "payer", "request_id", "department")
JSON_COLUMNS = {"rules_json": "rules", "advice_json": "advice", "notes_json": "notes", "explanation_json": "explanation"}
DEFAULT_LANG = "en"


@lru_cache(maxsize=4)
def _read_lines(path: str, mtime_ns: int) -> pd.DataFrame:
    """Parsed lines file. Keyed by modification time, so a rewritten file is never served stale."""
    return pd.read_parquet(path)


def load_lines(path: Path) -> pd.DataFrame:
    return _read_lines(str(path), path.stat().st_mtime_ns)


def filter_lines(
    lines: pd.DataFrame, view: str, family: str | None = None, code: str | None = None, payer: str | None = None,
    service: str | None = None, department: str | None = None, light: str | None = None, q: str | None = None,
) -> pd.DataFrame:
    if view == "needs_action":
        lines = lines[lines["light"].isin(FLAGGED_LIGHTS)]
    elif view == "not_assessed":
        lines = lines[lines["assessment"].eq("not_assessed")]
    for column, value in (("reason_family", family), ("reason_code", code), ("payer", payer), ("service_name", service),
                          ("department", department), ("light", light)):
        if value:
            lines = lines[lines[column].eq(value)]
    needle = (q or "").strip().lower()
    if needle:
        hit = pd.Series(False, index=lines.index)
        for column in SEARCH_COLUMNS:
            hit |= lines[column].fillna("").astype(str).str.lower().str.contains(needle, regex=False)
        lines = lines[hit]
    return lines


def sort_lines(lines: pd.DataFrame, sort: str, order: str) -> pd.DataFrame:
    """Stable sort; missing values always last; ties broken by file order so pages never reshuffle."""
    return lines.sort_values([SORT_COLUMNS[sort], "row"], ascending=[order == "asc", True], na_position="last", kind="stable")


def line_payload(record: dict, lang: str = DEFAULT_LANG) -> dict:
    """One line for the API: the texts in `lang` (falling back to English), the other languages' columns dropped."""
    text_columns = {f"{base}_{code}" for base in JSON_COLUMNS for code in LANGS} | set(JSON_COLUMNS)
    out = {k: v for k, v in record.items() if k not in text_columns}
    for base, name in JSON_COLUMNS.items():
        raw = record.get(f"{base}_{lang}")
        if not isinstance(raw, str):
            raw = record.get(f"{base}_{DEFAULT_LANG}", record.get(base))  # `base` alone: a file written before both languages were stored
        out[name] = json.loads(raw) if isinstance(raw, str) else ([] if name != "explanation" else None)
    return json_safe(out)


def register_batch_routes(app: FastAPI, get_db: Callable, work_dir_of: Callable[[Request], Path]) -> None:
    def owned_done(db: Session, user: User, batch_id: str) -> Batch:
        batch = db.get(Batch, batch_id)
        if batch is None or batch.tenant_id != user.tenant_id:
            raise ApiError(404, "not_found", "Batch not found")
        if batch.status != "done":
            raise ApiError(409, "not_ready", "The result is not ready")
        return batch

    def existing(request: Request, batch_id: str) -> tuple[Path, Path]:
        summary, lines = report_paths(work_dir_of(request), batch_id)
        if not summary.exists() or not lines.exists():
            raise ApiError(409, "not_ready", "This batch has no report (it was processed before reports existed); upload it again")
        return summary, lines

    @app.get("/v1/batches")
    def list_batches(user: User = Depends(require_role("viewer")), db: Session = Depends(get_db)):
        rows = db.scalars(
            select(Batch).where(Batch.tenant_id == user.tenant_id).order_by(Batch.created_at.desc()).limit(HISTORY_LIMIT)
        ).all()
        return {"batches": [
            {"batch_id": b.id, "filename": b.filename, "status": b.status, "rows_total": b.rows_total, "created_at": b.created_at.isoformat()}
            for b in rows
        ]}

    @app.get("/v1/batches/{batch_id}/summary")
    def batch_summary(batch_id: str, request: Request, user: User = Depends(require_role("viewer")), db: Session = Depends(get_db)):
        batch = owned_done(db, user, batch_id)
        summary_path, _ = existing(request, batch_id)
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        summary["filename"] = batch.filename
        return summary

    @app.get("/v1/batches/{batch_id}/lines")
    def batch_lines(
        batch_id: str, request: Request, view: Literal["needs_action", "not_assessed", "all"] = "needs_action",
        family: str | None = None, code: str | None = None, payer: str | None = None, service: str | None = None,
        department: str | None = None, light: Literal["red", "yellow", "green", "grey"] | None = None, q: str | None = None,
        sort: Literal["amount", "p_cut", "payer", "service", "department"] = "amount", order: Literal["asc", "desc"] = "desc",
        lang: Literal["en", "ar"] = "en",
        page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
        user: User = Depends(require_role("viewer")), db: Session = Depends(get_db),
    ):
        owned_done(db, user, batch_id)
        _, lines_path = existing(request, batch_id)
        picked = sort_lines(filter_lines(load_lines(lines_path), view, family, code, payer, service, department, light, q), sort, order)
        start = (page - 1) * page_size
        records = picked.iloc[start:start + page_size].to_dict("records")
        return {"total": int(len(picked)), "page": page, "page_size": page_size, "lines": [line_payload(r, lang) for r in records]}
