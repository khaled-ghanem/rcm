"""Denial Recovery: the denied lines of the adjudicated files, grouped into cases the team can work one by one.

A case is one request and one reason (the first CHI code, or the reason group when there is no code): the unit an
appeal is written for. Pure functions on the outcomes table; nothing here names a patient.
"""

from __future__ import annotations

from datetime import date

import pandas as pd

from rcm.outcomes.intelligence import _share
from rcm.outcomes.reasons import info_for

MIN_EVIDENCE_LINES = 20  # fewer lines than this and the history is not shown as evidence
MAX_SERVICES = 5
STATUSES = ("open", "in_progress", "appealed", "recovered", "lost", "closed")
CLOSED_STATUSES = ("recovered", "lost", "closed")
CASE_COLUMNS = (
    "case_id", "request_id", "payer", "payer_ar", "reason_group", "reason_code", "reason_text", "reason_text_ar", "payer_remark",
    "lines", "amount_denied", "amount", "outcome", "services", "services_ar", "service_date", "decision_date", "age_days",
    "batch_id", "owner", "fixability", "action", "checklist",
)


def _first_code(chi_codes: object) -> str:
    return str(chi_codes).split("|")[0] if isinstance(chi_codes, str) and chi_codes else ""


def _first(series: pd.Series) -> str:
    values = series.dropna().astype(str).str.strip()
    values = values[values.ne("")]
    return str(values.iloc[0]) if len(values) else ""


def _join_unique(series: pd.Series) -> list[str]:
    seen = dict.fromkeys(v for v in series.dropna().astype(str).str.strip() if v)
    return list(seen)[:MAX_SERVICES]


def age_in_days(decision_date: str | None, service_date: str | None, as_of: date) -> int | None:
    """Days since the payer answered (or, without a decision date, since the service). None when neither is known."""
    for text in (decision_date, service_date):
        if text:
            try:
                return max((as_of - date.fromisoformat(text)).days, 0)
            except ValueError:
                continue
    return None


def build_cases(outcomes: pd.DataFrame, as_of: date | None = None) -> pd.DataFrame:
    """One row per (request, reason). Empty frame with the case columns when nothing was denied."""
    as_of = as_of or date.today()
    denied = outcomes[outcomes["denied"]].copy()
    if denied.empty:
        return pd.DataFrame(columns=list(CASE_COLUMNS))
    denied["reason_code"] = denied["chi_codes"].map(_first_code)
    denied["reason_key"] = denied["reason_code"].where(denied["reason_code"].ne(""), denied["reason_group"])
    request = denied["request_id"].fillna("").astype(str).str.strip()
    denied["request_ref"] = request.where(request.ne(""), "row-" + denied["row"].astype(str))
    rows = []
    for (ref, key), part in denied.groupby(["request_ref", "reason_key"], sort=False):
        info = info_for(str(part["reason_group"].iloc[0]))
        decision, service = _first(part["decision_date"]), _first(part["service_date"])
        rows.append({
            "case_id": f"{ref}|{key}", "request_id": "" if str(ref).startswith("row-") else str(ref),
            "payer": _first(part["payer"]), "payer_ar": _first(part.get("payer_ar", pd.Series(dtype=object))),
            "reason_group": str(part["reason_group"].iloc[0]), "reason_code": str(part["reason_code"].iloc[0]),
            "reason_text": _first(part["reason_text"]), "reason_text_ar": _first(part.get("reason_text_ar", pd.Series(dtype=object))),
            "payer_remark": _first(part["payer_remark"]), "lines": int(len(part)),
            "amount_denied": float(part["amount_denied"].sum()), "amount": float(part["amount"].sum()),
            "outcome": "rejected" if part["outcome"].eq("rejected").all() else "approved_partial" if part["outcome"].eq("approved_partial").all() else "mixed",
            "services": _join_unique(part["service_name"]), "services_ar": _join_unique(part.get("service_name_ar", pd.Series(dtype=object))),
            "service_date": service, "decision_date": decision, "age_days": age_in_days(decision, service, as_of),
            "batch_id": str(part["batch_id"].iloc[-1]) if "batch_id" in part else "",
            "owner": info.owner, "fixability": info.fixability, "action": info.action, "checklist": list(info.checklist),
        })
    return pd.DataFrame(rows, columns=list(CASE_COLUMNS))


def late_approval_evidence(outcomes: pd.DataFrame, payer: str, reason_group: str) -> dict | None:
    """How often a line with this payer and reason ended up approved in spite of an earlier rejection code.

    Read it as "payers do change their mind on this kind of denial", not as a success rate: a line that stayed rejected and
    was never appealed does not appear. None when there are too few lines to say anything.
    """
    same_payer = outcomes["payer"].eq(payer)
    denied = int((same_payer & outcomes["denied"] & outcomes["reason_group"].eq(reason_group)).sum())
    late = int((same_payer & outcomes["stale_denial"] & outcomes["stale_group"].eq(reason_group)).sum())
    total = denied + late
    if total < MIN_EVIDENCE_LINES:
        return None
    return {"late_approved": late, "denied": denied, "share": _share(late, total)}


def filter_cases(cases: pd.DataFrame, payer: str | None = None, reason_group: str | None = None, q: str | None = None) -> pd.DataFrame:
    if payer:
        cases = cases[cases["payer"].eq(payer)]
    if reason_group:
        cases = cases[cases["reason_group"].eq(reason_group)]
    needle = (q or "").strip().lower()
    if needle:
        haystack = cases["request_id"].astype(str) + " " + cases["payer"].astype(str) + " " + cases["reason_code"].astype(str) + " " \
            + cases["services"].map(lambda s: " ".join(s)).astype(str) + " " + cases["payer_ar"].astype(str)
        cases = cases[haystack.str.lower().str.contains(needle, regex=False)]
    return cases


SORTS = {"amount": "amount_denied", "age": "age_days", "payer": "payer"}


def sort_cases(cases: pd.DataFrame, sort: str, order: str) -> pd.DataFrame:
    return cases.sort_values([SORTS[sort], "case_id"], ascending=[order == "asc", True], na_position="last", kind="stable")
