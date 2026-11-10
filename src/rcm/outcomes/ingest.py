"""An adjudicated upload (the payer's answers included) turned into one tidy outcomes table.

`build_outcomes` is pure: a cleaned frame (`clean_answers`: the one normalizer, then the saved aliases) in, one row
per line out. `process_adjudicated` is the file-level step used by the batch runner. The table holds no patient data:
no age, diagnosis, complaint, patient id or member key.

Money: `amount_denied` is the request amount of a rejected line and the shortfall of a partially approved one. A fully
approved line with a lower approved amount is a co-pay or a contracted price, never a denial.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from rcm.batch.excel import UploadError, read_original, read_upload
from rcm.batch.report import detect_file_kind
from rcm.data.claims_parser import AMOUNT_TOL, clean_claims, extract_chi_codes, reason_group
from rcm.data.name_mapping import apply_name_mapping
from rcm.models.reference import ReferenceProfile
from rcm.models.registry import Registry, RegistryError
from rcm.models.service import ScoringService

DENIED_OUTCOMES = ("rejected", "approved_partial")
MAX_REASON_TEXTS = 300  # distinct reason texts sent for translation per file; the rest stay in the payer's own words
NAME_COLUMNS = ("payer", "department", "service_name", "service_category")
OUTCOME_COLUMNS = (
    "row", "request_id", "request_key", "service_date", "month", "decision_date", "payer", "department", "service_category",
    "service_code", "service_name", "quantity", "amount", "approved_amount", "outcome", "denied", "amount_denied",
    "reason_group", "reason_text", "chi_codes", "payer_remark", "stale_denial", "stale_text", "stale_group", "auditor_light", "auditor_p_cut",
    "auditor_assessed",
)
ARABIC_OUTCOME_COLUMNS = ("payer_ar", "department_ar", "service_name_ar", "service_category_ar", "reason_text_ar")


class NotAdjudicated(UploadError):
    """The file has no payer answers: it belongs to the Auditor, not here."""


def _text(series: pd.Series) -> pd.Series:
    return series.astype("object").where(series.notna(), "").astype(str).str.strip()


def _or_none(series: pd.Series) -> pd.Series:
    text = _text(series)
    return text.where(text.ne(""), None)


def _date_text(series: pd.Series) -> pd.Series:
    return series.dt.strftime("%Y-%m-%d").astype(object).where(series.notna(), None)


def amount_denied(outcome: pd.Series, amount: pd.Series, approved: pd.Series) -> pd.Series:
    """Rejected: the whole request amount. Partial: what the payer did not approve (never negative, 0 when unknown)."""
    shortfall = (amount - approved).where(approved.notna(), 0.0).clip(lower=0.0)
    shortfall = shortfall.where(shortfall.gt(AMOUNT_TOL), 0.0)
    return pd.Series(
        [a if o == "rejected" else (s if o == "approved_partial" else 0.0) for o, a, s in zip(outcome, amount, shortfall, strict=True)],
        index=outcome.index, dtype=float,
    )


def stale_groups(clean: pd.DataFrame) -> pd.Series:
    """For an approved line that still carries an old rejection code: the reason group that code belongs to (else "")."""
    stale = clean["stale_denial"].astype(bool)
    texts = clean["rejection_reason_norm"].fillna("").astype(str)
    return pd.Series(
        [reason_group(extract_chi_codes(t), t) if flag else "" for flag, t in zip(stale, texts, strict=True)], index=clean.index, dtype=object
    )


def build_outcomes(clean: pd.DataFrame, scored: pd.DataFrame | None = None) -> pd.DataFrame:
    """One row per uploaded line. `scored` (the Auditor's view of the same lines, made WITHOUT the answers) adds what the
    Auditor would have said, so the file can show how much of the loss it would have caught."""
    clean = clean.reset_index(drop=True)
    amount = clean["request_amount"].astype(float).fillna(0.0)
    approved = clean["approved_amount"].astype(float)
    name = _text(clean["service_name"])
    outcome = clean["outcome"].astype(str)
    denied = outcome.isin(DENIED_OUTCOMES)
    frame = pd.DataFrame({
        "row": clean.index.to_numpy() + 2,
        "request_id": _text(clean["request_group_id"]),
        "request_key": _text(clean["request_key"]),
        "service_date": _date_text(clean["event_dt"]),
        "month": _or_none(clean["event_month"]),
        "decision_date": _date_text(clean["decision_dt"]),
        "payer": _text(clean["payer"]),
        "department": _or_none(clean["department"]),
        "service_category": _or_none(clean["service_category"]),
        "service_code": _or_none(clean["service_code"]),
        "service_name": name.where(name.ne(""), _text(clean["service_key"])),
        "quantity": clean["request_qty"].astype(float),
        "amount": amount,
        "approved_amount": approved,
        "outcome": outcome,
        "denied": denied,
        "amount_denied": amount_denied(outcome, amount, approved),
        "reason_group": clean["reason_group"].astype(str),
        "reason_text": _or_none(clean["reason_text"]),
        "chi_codes": _or_none(clean["chi_codes"]),
        "payer_remark": _or_none(clean["remarks_norm"]),
        "stale_denial": clean["stale_denial"].astype(bool),
        "stale_text": clean["stale_text"].astype(bool),
        "stale_group": stale_groups(clean),
    })
    if scored is not None:
        scored = scored.reset_index(drop=True)
        assessed = scored["assessment"].eq("scored")
        frame["auditor_light"] = scored["light"].astype(str)
        frame["auditor_p_cut"] = scored["p_cut"].astype(float).where(assessed)
        frame["auditor_assessed"] = assessed
    else:
        frame["auditor_light"], frame["auditor_p_cut"], frame["auditor_assessed"] = "", float("nan"), False
    return frame[list(OUTCOME_COLUMNS)]


def add_arabic(outcomes: pd.DataFrame, labels: Mapping[str, str]) -> pd.DataFrame:
    """The Arabic twin of each name column and of the reason text. A name without a translation keeps an empty twin."""
    out = outcomes.copy()
    for column in (*NAME_COLUMNS, "reason_text"):
        out[f"{column}_ar"] = _text(out[column]).map(lambda v: labels.get(v, ""))
    return out


def texts_to_localize(outcomes: pd.DataFrame) -> set[str]:
    names: set[str] = set()
    for column in NAME_COLUMNS:
        names.update(v for v in _text(outcomes[column]).unique() if v)
    reasons = _text(outcomes.loc[outcomes["denied"], "reason_text"])
    top = reasons[reasons.ne("")].value_counts().head(MAX_REASON_TEXTS).index
    return names | set(top)


def summary_of(batch_id: str, filename: str, outcomes: pd.DataFrame, kind_info: dict) -> dict:
    months = sorted(m for m in outcomes["month"].dropna().unique())
    return {
        "batch_id": batch_id, "filename": filename, "kind": "adjudicated", "rows": int(len(outcomes)),
        "denied_lines": int(outcomes["denied"].sum()), "amount": float(outcomes["amount"].sum()),
        "amount_denied": float(outcomes["amount_denied"].sum()),
        "first_month": months[0] if months else None, "last_month": months[-1] if months else None,
        "unknown_lines": int(outcomes["outcome"].eq("unknown").sum()), "response_columns": kind_info["response_columns"],
        "status_share": kind_info["status_share"],
    }


@dataclass(frozen=True)
class AnswerNames:
    """What names an answer file is cleaned with: the model version's service-code map and reference names."""

    service_map: dict[str, str] = field(default_factory=dict)
    reference: ReferenceProfile | None = None


def load_names(registry_dir: str | Path, alias: str = "production") -> AnswerNames:
    """The names of the model version the suite serves, without loading the model (an Insights deployment). With no
    model on disk the file is cleaned without them, as the suite would clean it without a model."""
    try:
        service_map, reference = Registry(registry_dir).names("full", alias)
    except (RegistryError, FileNotFoundError, ValueError):
        return AnswerNames()
    return AnswerNames(service_map, reference)


def clean_answers(full: pd.DataFrame, names: AnswerNames, aliases: Mapping[str, Mapping[str, str]] | None) -> pd.DataFrame:
    """The one way an answer file is cleaned, on every profile: the one normalizer with the service-code map, then the
    tenant's saved aliases and formatting-only matches against the reference names (similar names never)."""
    clean, _ = clean_claims(full, date_order="MDY", service_map=names.service_map, trust_clinical=True)
    return apply_name_mapping(clean, names.reference, aliases)


def outcome_paths(work_dir: Path, batch_id: str) -> tuple[Path, Path]:
    return work_dir / f"{batch_id}_outcomes_summary.json", work_dir / f"{batch_id}_outcomes.parquet"


def process_adjudicated(
    service: ScoringService | None, input_path: str | Path, summary_path: Path, outcomes_path: Path, batch_id: str,
    tenant_id: str = "", aliases: Mapping[str, Mapping[str, str]] | None = None,
    localize: Callable[[Iterable[str]], Mapping[str, str]] | None = None, names: AnswerNames | None = None,
) -> dict[str, int]:
    """Read the file with the payer's answers, tabulate every line, also score it blind for the back-test, write both files.

    Both paths clean the file the same way (`clean_answers`); with a model the names are the served model's, without
    one (an Insights deployment) `names` carries the same files read from the registry, and nothing is scored."""
    original = read_original(input_path)
    info = detect_file_kind(original)
    if info["kind"] != "adjudicated":
        raise NotAdjudicated(
            "This file has no payer answers (status of each line). Upload it in the Auditor, or export it again with the status columns."
        )
    full = read_upload(input_path, keep_response=True)
    if service is not None:
        names = AnswerNames(service.service_map, service.reference)
    clean = clean_answers(full, names or AnswerNames(), aliases)
    scored = None if service is None else service.score_frame(read_upload(input_path), tenant_id, "en", aliases)  # blind
    outcomes = build_outcomes(clean, scored)
    if localize is not None:
        outcomes = add_arabic(outcomes, localize(texts_to_localize(outcomes)))
    else:
        outcomes = add_arabic(outcomes, {})
    summary_path.write_text(
        json.dumps(summary_of(batch_id, Path(input_path).name, outcomes, info), ensure_ascii=False), encoding="utf-8"
    )
    outcomes.to_parquet(outcomes_path, index=False)
    return {"rows": len(outcomes), "denied": int(outcomes["denied"].sum())}


