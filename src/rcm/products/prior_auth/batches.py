"""Routes that read a finished batch: the history, the dashboard summary, the lines to act on and the correction
worklist (lines grouped by request, with each issue's done / not-a-problem mark)."""

from __future__ import annotations

import json
import re
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal

import pandas as pd
from fastapi import Depends, FastAPI, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from rcm.admin import branches
from rcm.advice.evidence import build_evidence
from rcm.advice.service import standard_advice
from rcm.batch import worklist
from rcm.batch.report import ARABIC_COLUMNS, FLAGGED_LIGHTS, LANGS, report_paths
from rcm.batch.storage import fetch_file
from rcm.db.models import Batch, WorklistMark
from rcm.jsonutil import json_safe
from rcm.models.measured import measured_for
from rcm.models.schemas import AdviceOut
from rcm.outcomes.memory import tenant_memory
from rcm.platform.errors import ApiError
from rcm.platform.identity import User, require_role
from rcm.platform.sandbox import is_sandbox

HISTORY_LIMIT = 20
MAX_PAGE_SIZE = 200
ISSUE_KEY = re.compile(r"^\d+:[A-Za-z0-9_.-]{1,100}$")
_worklists: OrderedDict[tuple, list[dict]] = OrderedDict()  # built requests per (file, version, language, rules, model)
WORKLIST_CACHE = 4
SORT_COLUMNS = {"amount": "amount", "p_cut": "p_cut", "payer": "payer", "service": "service_name", "department": "department"}
SEARCH_COLUMNS = ("service_name", "service_code", "payer", "request_id", "department", "service_name_ar", "payer_ar", "department_ar")
JSON_COLUMNS = {"rules_json": "rules", "advice_json": "advice", "notes_json": "notes", "explanation_json": "explanation", "factors_json": "factors"}
DEFAULT_LANG = "en"
# the display name of each name field in the requested language: label field -> (original field, Arabic twin)
LABELS = {"payer_label": ("payer", "payer_ar"), "department_label": ("department", "department_ar"),
          "service_label": ("service_name", "service_name_ar"), "category_label": ("service_category", "service_category_ar")}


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
        for column in (c for c in SEARCH_COLUMNS if c in lines.columns):
            hit |= lines[column].fillna("").astype(str).str.lower().str.contains(needle, regex=False)
        lines = lines[hit]
    return lines


def sort_lines(lines: pd.DataFrame, sort: str, order: str) -> pd.DataFrame:
    """Stable sort; missing values always last; ties broken by file order so pages never reshuffle."""
    return lines.sort_values([SORT_COLUMNS[sort], "row"], ascending=[order == "asc", True], na_position="last", kind="stable")


def line_payload(record: dict, lang: str = DEFAULT_LANG) -> dict:
    """One line for the API: the texts in `lang` (falling back to English), the other languages' columns dropped."""
    text_columns = {f"{base}_{code}" for base in JSON_COLUMNS for code in LANGS} | set(JSON_COLUMNS)
    out = {k: v for k, v in record.items() if k not in text_columns and k not in ARABIC_COLUMNS}
    for label, (original, twin) in LABELS.items():  # a name without an Arabic form is shown as it is
        arabic = record.get(twin)
        out[label] = arabic if lang == "ar" and isinstance(arabic, str) and arabic.strip() else record.get(original)
    for base, name in JSON_COLUMNS.items():
        raw = record.get(f"{base}_{lang}")
        if not isinstance(raw, str):
            raw = record.get(f"{base}_{DEFAULT_LANG}", record.get(base))  # `base` alone: a file written before both languages were stored
        out[name] = json.loads(raw) if isinstance(raw, str) else ([] if name != "explanation" else None)
    return json_safe(out)


class MarkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    issue_key: str = Field(max_length=120)
    request_id: str = Field(min_length=1, max_length=64)
    status: Literal["done", "dismissed", "open"]
    reason: Literal["already_documented", "payer_accepts", "intended", "data_wrong", "other"] | None = None
    kind: str | None = Field(default=None, max_length=16)
    rule_id: str | None = Field(default=None, max_length=64)


def worklist_requests(lines_path: Path, lang: str, svc, tenant_id: str) -> list[dict]:
    """The batch's requests with issues (before marks), built once per lines file, language, rule set and model."""
    rules = svc.rules_for(tenant_id)
    key = (str(lines_path), lines_path.stat().st_mtime_ns, lang, rules.version, svc.model_info.version)
    if key in _worklists:
        _worklists.move_to_end(key)
        return _worklists[key]
    lines = worklist.worklist_rows(load_lines(lines_path))
    precision = (svc.predictor.full.metrics.get("valid") or {}).get("policy", {}).get("precision")
    payloads = (line_payload(r, lang) for r in lines.to_dict("records"))
    built = worklist.build_requests(payloads, lang, {r.id: r for r in rules.all_rules}, precision)
    _worklists[key] = built
    while len(_worklists) > WORKLIST_CACHE:
        _worklists.popitem(last=False)
    return built


def load_marks(db: Session, tenant_id: str, batch_id: str) -> dict[str, dict]:
    rows = db.scalars(select(WorklistMark).where(WorklistMark.tenant_id == tenant_id, WorklistMark.batch_id == batch_id))
    return {m.issue_key: {"status": m.status, "reason": m.reason} for m in rows}


def service_of(kind: str) -> str:
    """The service a batch belongs to: prior-authorization files, or the payers' answer files (Insights)."""
    return "insights" if kind == "adjudicated" else "prior_auth"


def register_batch_routes(app: FastAPI, get_db: Callable, work_dir_of: Callable[[Request], Path]) -> None:
    def owned_done(db: Session, user: User, batch_id: str) -> Batch:
        batch = db.get(Batch, batch_id)
        if batch is None or batch.tenant_id != user.tenant_id or not branches.visible(
                batch.site_id, branches.reach(db, user, [service_of(batch.kind)])):
            raise ApiError(404, "not_found", "Batch not found")
        if batch.status != "done":
            raise ApiError(409, "not_ready", "The result is not ready")
        return batch

    def existing(request: Request, batch_id: str) -> tuple[Path, Path]:
        summary, lines = report_paths(work_dir_of(request), batch_id)
        if not (fetch_file(summary) and fetch_file(lines)):  # with S3, written by the worker on another machine
            raise ApiError(409, "not_ready", "This batch has no report (it was processed before reports existed); upload it again")
        return summary, lines

    @app.get("/v1/batches")
    def list_batches(kind: Literal["audit", "adjudicated"] = "audit", site: int | None = None,
                     user: User = Depends(require_role("viewer")), db: Session = Depends(get_db)):
        # a person's own branches within the service's, or the one asked for
        sites = branches.narrow(branches.reach(db, user, [service_of(kind)]), site)
        query = select(Batch).where(Batch.tenant_id == user.tenant_id, Batch.kind == kind)
        if sites is not None:
            query = query.where(branches.clause(Batch.site_id, sites))
        rows = db.scalars(query.order_by(Batch.created_at.desc()).limit(HISTORY_LIMIT)).all()
        return {"batches": [
            {"batch_id": b.id, "filename": b.filename, "status": b.status, "rows_total": b.rows_total,
             "created_at": b.created_at.isoformat(), "site_id": b.site_id}
            for b in rows
        ]}

    @app.get("/v1/batches/{batch_id}/summary")
    def batch_summary(batch_id: str, request: Request, user: User = Depends(require_role("viewer")), db: Session = Depends(get_db)):
        batch = owned_done(db, user, batch_id)
        summary_path, _ = existing(request, batch_id)
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        summary["filename"] = batch.filename
        if is_sandbox(db, user.tenant_id):  # synthetic answers say nothing about the model: its real hold-out does
            summary["actual"] = None
            summary["measured"] = measured_for(request.app.state.service, user.tenant_id)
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
        payloads = [line_payload(r, lang) for r in records]
        memory = tenant_memory(db, user.tenant_id, work_dir_of(request))  # what these payers did here before
        for line in payloads:
            line["payer_memory"] = memory.recall(line.get("payer"), line.get("service_code"), line.get("service_name")) if memory else None
        return {"total": int(len(picked)), "page": page, "page_size": page_size, "lines": payloads}

    @app.get("/v1/batches/{batch_id}/requests")
    def batch_requests(
        batch_id: str, request: Request,
        kind: Literal["documentation", "price", "duplicate", "no_pa", "data", "review"] | None = None,
        risk: Literal["high", "mid", "skip"] | None = None, q: str | None = None, open_only: bool = False,
        lang: Literal["en", "ar"] = "en", page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=MAX_PAGE_SIZE),
        user: User = Depends(require_role("viewer")), db: Session = Depends(get_db),
    ):
        """The correction worklist: requests to fix before sending, the most money at risk first."""
        owned_done(db, user, batch_id)
        _, lines_path = existing(request, batch_id)
        requests = worklist.apply_marks(worklist_requests(lines_path, lang, request.app.state.service, user.tenant_id),
                                        load_marks(db, user.tenant_id, batch_id))
        picked = worklist.select(requests, kind, risk, q, open_only)
        start = (page - 1) * page_size
        return json_safe({"total": len(picked), "page": page, "page_size": page_size, "summary": worklist.summary(requests),
                          "requests": picked[start:start + page_size]})

    @app.put("/v1/batches/{batch_id}/marks")
    def mark_issue(batch_id: str, body: MarkIn, user: User = Depends(require_role("operator")),
                   db: Session = Depends(get_db)):
        """Done or not a problem for one issue; `open` clears the mark."""
        owned_done(db, user, batch_id)
        if not ISSUE_KEY.match(body.issue_key):
            raise ApiError(422, "invalid_mark", "Unknown issue key")
        if body.status == "dismissed" and body.reason is None:
            raise ApiError(422, "invalid_mark", "Say why it is not a problem")
        row = db.scalar(select(WorklistMark).where(WorklistMark.tenant_id == user.tenant_id,
                                                   WorklistMark.batch_id == batch_id,
                                                   WorklistMark.issue_key == body.issue_key))
        if body.status == "open":
            if row is not None:
                db.delete(row)
                db.commit()
            return {"issue_key": body.issue_key, "status": None}
        if row is None:
            row = WorklistMark(tenant_id=user.tenant_id, batch_id=batch_id, issue_key=body.issue_key)
            db.add(row)
        row.request_id, row.kind, row.rule_id = body.request_id, body.kind, body.rule_id
        row.status, row.reason = body.status, body.reason if body.status == "dismissed" else None
        row.user_id, row.updated_at = user.user_id, datetime.now(UTC)
        db.commit()
        return {"issue_key": body.issue_key, "status": row.status, "reason": row.reason}

    @app.get("/v1/batches/{batch_id}/lines/{row}/advice", response_model=AdviceOut)
    def line_advice(
        batch_id: str, row: int, request: Request, lang: Literal["en", "ar"] = "en",
        user: User = Depends(require_role("viewer")), db: Session = Depends(get_db),
    ):
        """Wording of the next steps for one flagged line. Falls back to the standard wording whenever the model is
        off, unavailable, or its answer fails a check; the caller can tell by `source`."""
        owned_done(db, user, batch_id)
        _, lines_path = existing(request, batch_id)
        lines = load_lines(lines_path)
        match = lines[lines["row"].eq(row)]
        if match.empty:
            raise ApiError(404, "not_found", "Line not found")
        record = line_payload(match.iloc[0].to_dict(), lang)
        evidence = build_evidence(record, lang)
        needs_advice = record["light"] in FLAGGED_LIGHTS or bool(record.get("borderline"))
        advice_service = request.app.state.advice
        if not needs_advice or not advice_service.enabled:
            return AdviceOut(**standard_advice(evidence, "llm_disabled" if needs_advice else "not_flagged").__dict__)
        request.app.state.advice_limiter.check(user.user_id)
        return AdviceOut(**advice_service.advise(db, user.tenant_id, evidence).__dict__)
