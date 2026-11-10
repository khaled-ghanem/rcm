"""Denial Intelligence and Denial Recovery: routes over the tenant's adjudicated files."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal

import pandas as pd
from fastapi import Depends, FastAPI, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from rcm.admin import branches
from rcm.db.models import RecoveryCase
from rcm.jsonutil import json_safe
from rcm.models.measured import measured_for
from rcm.outcomes.appeal import AppealService
from rcm.outcomes.intelligence import (
    MIN_LINES,
    TOP,
    apply_filters,
    build_intelligence,
    denied_lines,
    known_lines,
)
from rcm.outcomes.recovery import (
    CLOSED_STATUSES,
    STATUSES,
    build_cases,
    filter_cases,
    late_approval_evidence,
    sort_cases,
)
from rcm.outcomes.store import batch_files, combine
from rcm.outcomes.words import WORDS, label
from rcm.platform.clinical_text import tenant_scope
from rcm.platform.errors import ApiError
from rcm.platform.hashing import hash_identifier
from rcm.platform.identity import User, require_role
from rcm.platform.sandbox import is_sandbox

MAX_PAGE_SIZE = 100
MIN_TRACKED = 5  # closed cases a payer and reason need before our own appeal history is shown


@lru_cache(maxsize=4)
def _combined(files: tuple[tuple[str, str, int], ...]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(outcomes, cases) for a set of files. Keyed by file names and modification times, so a new upload is never served stale."""
    outcomes = combine(files)
    return outcomes, (build_cases(outcomes) if len(outcomes) else build_cases(pd.DataFrame(columns=["denied"])))


class StatusBody(BaseModel):
    case_id: str = Field(min_length=1, max_length=300)
    status: Literal["open", "in_progress", "appealed", "recovered", "lost", "closed"]
    recovered_amount: float | None = Field(default=None, ge=0)
    note: str | None = Field(default=None, max_length=500)


class LetterBody(BaseModel):
    case_id: str = Field(min_length=1, max_length=300)
    lang: Literal["en", "ar"] = "en"



def payer_options(outcomes: pd.DataFrame, lang: str) -> list[dict]:
    """Payers to filter by: `value` is what the API filters on (the file's name), `label` what the person reads."""
    pairs = outcomes[["payer", "payer_ar"]].drop_duplicates(subset=["payer"]) if "payer_ar" in outcomes else outcomes[["payer"]].assign(payer_ar="")
    options = [{"value": p, "label": (a if lang == "ar" and isinstance(a, str) and a.strip() else p)} for p, a in zip(pairs["payer"], pairs["payer_ar"], strict=True) if str(p).strip()]
    return sorted(options, key=lambda o: o["label"])


def register_outcome_routes(
    app: FastAPI, get_db: Callable, work_dir_of: Callable[[Request], Path], hash_secret: str,
) -> None:
    def data_for(request: Request, db: Session, user: User):
        """The answers this person may see: their branches', or (the `site` filter) one branch's."""
        asked = request.query_params.get("site")
        service = "recovery" if request.url.path.startswith("/v1/outcomes/recovery") else "insights"
        sites = branches.narrow(branches.reach(db, user, [service]), int(asked) if asked and asked.isdigit() else None)
        files = batch_files(db, user.tenant_id, work_dir_of(request), sites=sites)
        if not files:
            return None, None
        return _combined(files)

    def key_of(case_id: str) -> str:
        return hash_identifier(case_id, hash_secret)

    def tracking(db: Session, tenant_id: str) -> dict[str, RecoveryCase]:
        return {r.case_key: r for r in db.scalars(select(RecoveryCase).where(RecoveryCase.tenant_id == tenant_id)).all()}

    def segment_filters(reason: str | None, department: str | None, service: str | None, category: str | None) -> dict:
        return {"reason_group": reason, "department": department, "service_name": service, "service_category": category}

    @app.get("/v1/outcomes/intelligence")
    def intelligence(
        request: Request, lang: Literal["en", "ar"] = "en", from_month: str | None = Query(None, pattern=r"^\d{4}-\d{2}$"),
        to_month: str | None = Query(None, pattern=r"^\d{4}-\d{2}$"), payer: str | None = None,
        reason: str | None = Query(None, max_length=40), department: str | None = Query(None, max_length=200),
        service: str | None = Query(None, max_length=300), category: str | None = Query(None, max_length=100),
        min_lines: int = Query(MIN_LINES, ge=5, le=1000), top: int = Query(TOP, ge=1, le=50),
        user: User = Depends(require_role("viewer")), db: Session = Depends(get_db),
    ):
        """The view of the filtered answers; every filter narrows every section (the trend keeps all months)."""
        outcomes, _ = data_for(request, db, user)
        if outcomes is None:
            return {"empty": True}
        result = build_intelligence(outcomes, min_lines, top, from_month, to_month, payer,
                                    **segment_filters(reason, department, service, category))
        if result.get("empty"):
            return result
        for row in result["reasons"]:
            row.update(_labels(lang, row))
        rows = [*result["hotspots"], *result["by_reason"], *(r for b in result["breakdowns"].values() for r in b["rows"])]
        for row in rows:
            row.update(_labels(lang, row))
            row["label"] = row["value_ar"] if lang == "ar" and row["value_ar"] else row["value"]
            if row.get("top_reason"):
                row["top_reason_label"] = label(lang, "reason_group", row["top_reason"])
        result["words"] = {"currency": WORDS[lang]["currency"]}
        result["scope"]["payers"] = payer_options(outcomes, lang)
        if is_sandbox(db, user.tenant_id):  # synthetic answers say nothing about the model: its real hold-out does
            result["backtest"] = None
            result["measured"] = measured_for(request.app.state.service, user.tenant_id)
        return json_safe(result)

    @app.get("/v1/outcomes/lines")
    def outcome_lines(
        request: Request, lang: Literal["en", "ar"] = "en", from_month: str | None = Query(None, pattern=r"^\d{4}-\d{2}$"),
        to_month: str | None = Query(None, pattern=r"^\d{4}-\d{2}$"), payer: str | None = None,
        reason: str | None = Query(None, max_length=40), department: str | None = Query(None, max_length=200),
        service: str | None = Query(None, max_length=300), category: str | None = Query(None, max_length=100),
        page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=MAX_PAGE_SIZE),
        user: User = Depends(require_role("viewer")), db: Session = Depends(get_db),
    ):
        """The denied lines behind the current view, most money first (no payer remark, no patient field)."""
        outcomes, _ = data_for(request, db, user)
        if outcomes is None:
            return {"total": 0, "page": page, "page_size": page_size, "lines": []}
        picked = denied_lines(known_lines(apply_filters(outcomes, from_month, to_month, payer,
                                                         **segment_filters(reason, department, service, category))))
        start = (page - 1) * page_size
        lines = [line_payload(row, lang) for row in picked.iloc[start:start + page_size].to_dict("records")]
        return json_safe({"total": int(len(picked)), "page": page, "page_size": page_size, "lines": lines})

    def line_payload(row: dict, lang: str) -> dict:
        def pick(name: str):  # the Arabic twin when the reader is Arabic and the twin exists
            twin = row.get(f"{name}_ar")
            return twin if lang == "ar" and isinstance(twin, str) and twin.strip() else row.get(name)

        return {**{k: v for k, v in row.items() if not k.endswith("_ar")}, "payer_label": pick("payer"),
                "department_label": pick("department"), "service_label": pick("service_name"),
                "reason_text": pick("reason_text"), "outcome_label": label(lang, "outcome", row["outcome"]),
                "reason_group_label": label(lang, "reason_group", row["reason_group"])}

    def _labels(lang: str, row: dict) -> dict:
        out = {}
        for field, category in (("reason_group", "reason_group"), ("owner", "owner"), ("fixability", "fixability"), ("action", "action")):
            if row.get(field):
                out[f"{field}_label"] = label(lang, category, row[field])
        return out

    def case_payload(row: dict, lang: str, saved: RecoveryCase | None, outcomes: pd.DataFrame, history: dict) -> dict:
        ar = lang == "ar"
        services = row["services_ar"] if ar and row["services_ar"] else row["services"]
        reason_text = row["reason_text_ar"] if ar and row["reason_text_ar"] else row["reason_text"]
        evidence = late_approval_evidence(outcomes, row["payer"], row["reason_group"])
        tracked = history.get((row["payer"], row["reason_group"]))
        payload = {k: v for k, v in row.items() if k not in ("payer_ar", "services_ar", "reason_text_ar", "checklist")}
        payload.update({
            "payer_label": row["payer_ar"] if ar and row["payer_ar"] else row["payer"], "services": list(services),
            "reason_text": reason_text or None,
            "reason_group_label": label(lang, "reason_group", row["reason_group"]), "owner_label": label(lang, "owner", row["owner"]),
            "fixability_label": label(lang, "fixability", row["fixability"]), "action_label": label(lang, "action", row["action"]),
            "outcome_label": label(lang, "outcome", row["outcome"]),
            "checklist": [{"key": k, "label": label(lang, "checklist", k)} for k in row["checklist"]],
            "late_approval": evidence, "tracked_history": tracked,
            "status": saved.status if saved else "open", "recovered_amount": saved.recovered_amount if saved else None,
            "note": saved.note if saved else None, "updated_at": saved.updated_at.isoformat() if saved else None,
        })
        return payload

    def history_of(saved: dict[str, RecoveryCase]) -> dict:
        frame = pd.DataFrame([{"payer": r.payer, "group": r.reason_group, "status": r.status, "stake": r.amount_at_stake or 0.0,
                               "got": r.recovered_amount or 0.0} for r in saved.values() if r.status in CLOSED_STATUSES])
        if frame.empty:
            return {}
        out = {}
        for (payer, group), part in frame.groupby(["payer", "group"]):
            if len(part) >= MIN_TRACKED:
                out[(payer, group)] = {"closed": int(len(part)), "recovered": int(part["status"].eq("recovered").sum()),
                                       "stake": float(part["stake"].sum()), "got": float(part["got"].sum())}
        return out

    @app.get("/v1/outcomes/recovery/cases")
    def recovery_cases(
        request: Request, lang: Literal["en", "ar"] = "en", payer: str | None = None, reason_group: str | None = None,
        status: Literal["all", "open", "in_progress", "appealed", "recovered", "lost", "closed", "active"] = "active",
        q: str | None = None, sort: Literal["amount", "age", "payer"] = "amount", order: Literal["asc", "desc"] = "desc",
        page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=MAX_PAGE_SIZE),
        user: User = Depends(require_role("viewer")), db: Session = Depends(get_db),
    ):
        outcomes, cases = data_for(request, db, user)
        if cases is None:
            return {"empty": True, "total": 0, "cases": []}
        saved = tracking(db, user.tenant_id)
        picked = sort_cases(filter_cases(cases, payer, reason_group, q), sort, order)
        state = picked["case_id"].map(lambda c: saved[key_of(c)].status if key_of(c) in saved else "open")
        if status == "active":
            picked = picked[~state.isin(CLOSED_STATUSES)]
        elif status != "all":
            picked = picked[state.eq(status)]
        start = (page - 1) * page_size
        history = history_of(saved)
        rows = picked.iloc[start:start + page_size].to_dict("records")
        return json_safe({
            "empty": False, "total": int(len(picked)), "page": page, "page_size": page_size,
            "payers": payer_options(outcomes[outcomes["denied"]], lang),
            "reason_groups": [{"value": g, "label": label(lang, "reason_group", g)} for g in sorted(cases["reason_group"].unique())],
            "cases": [case_payload(r, lang, saved.get(key_of(r["case_id"])), outcomes, history) for r in rows],
        })

    @app.get("/v1/outcomes/recovery/summary")
    def recovery_summary(request: Request, user: User = Depends(require_role("viewer")), db: Session = Depends(get_db)):
        _, cases = data_for(request, db, user)
        if cases is None:
            return {"empty": True}
        saved = tracking(db, user.tenant_id)
        status = cases["case_id"].map(lambda c: saved[key_of(c)].status if key_of(c) in saved else "open")
        recovered = sum((r.recovered_amount or 0.0) for r in saved.values() if r.status == "recovered")
        stake_closed = sum((r.amount_at_stake or 0.0) for r in saved.values() if r.status in CLOSED_STATUSES)
        counts = {s: int(status.eq(s).sum()) for s in STATUSES}
        working = cases[~status.isin(CLOSED_STATUSES)]
        return json_safe({
            "empty": False, "cases": int(len(cases)), "counts": counts, "amount_total": float(cases["amount_denied"].sum()),
            "amount_working": float(working["amount_denied"].sum()), "recovered_amount": float(recovered),
            "recovery_rate": (recovered / stake_closed) if stake_closed else None,
            "oldest_days": int(working["age_days"].max()) if working["age_days"].notna().any() else None,
        })

    @app.put("/v1/outcomes/recovery/status")
    def set_status(body: StatusBody, request: Request, user: User = Depends(require_role("operator")), db: Session = Depends(get_db)):
        _, cases = data_for(request, db, user)
        match = cases[cases["case_id"].eq(body.case_id)] if cases is not None else None
        if match is None or match.empty:
            raise ApiError(404, "not_found", "Case not found")
        if body.status != "recovered" and body.recovered_amount:
            raise ApiError(422, "validation_error", "A recovered amount needs the status 'recovered'")
        row = match.iloc[0]
        key = key_of(body.case_id)
        saved = db.scalar(select(RecoveryCase).where(RecoveryCase.tenant_id == user.tenant_id, RecoveryCase.case_key == key))
        if saved is None:
            saved = RecoveryCase(tenant_id=user.tenant_id, case_key=key, payer=row["payer"], reason_group=row["reason_group"],
                                 amount_at_stake=float(row["amount_denied"]), created_at=datetime.now(UTC))
            db.add(saved)
        saved.status, saved.note, saved.updated_by, saved.updated_at = body.status, body.note, user.user_id, datetime.now(UTC)
        saved.recovered_amount = body.recovered_amount if body.status == "recovered" else None
        db.commit()
        return {"case_id": body.case_id, "status": saved.status, "recovered_amount": saved.recovered_amount, "note": saved.note}

    @app.post("/v1/outcomes/recovery/letter")
    def appeal_letter(body: LetterBody, request: Request, user: User = Depends(require_role("operator")), db: Session = Depends(get_db)):
        _, cases = data_for(request, db, user)
        match = cases[cases["case_id"].eq(body.case_id)] if cases is not None else None
        if match is None or match.empty:
            raise ApiError(404, "not_found", "Case not found")
        appeals: AppealService = request.app.state.appeals
        if appeals.enabled:
            request.app.state.advice_limiter.check(user.user_id)
        with tenant_scope(user.tenant_id):  # an external model only for the tenants the guard allows
            letter = appeals.draft(match.iloc[0].to_dict(), body.lang)
        return {"source": letter.source, "subject": letter.subject, "body": letter.body, "model": letter.model,
                "fallback_reason": letter.fallback_reason, "enclosures": letter.enclosures}
