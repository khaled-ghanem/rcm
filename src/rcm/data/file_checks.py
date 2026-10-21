"""Group 1 checks: errors a person can fix before sending, found from the uploaded lines alone.

Each check is a boolean column on the cleaned frame; the rules in rules/rules.yaml read these columns, so
the wording, family and action of each check live in one place (the rule file), not here. NPHIES already
validates the structure of a claim; these checks catch the data-entry mistakes that still reach a payer.
"""

from __future__ import annotations

import pandas as pd

REQUIRED_TEXT = ("payer", "service_code", "service_category")
REQUIRED_NUMBERS = ("request_qty", "request_amount")
MAX_SERVICE_BEFORE_VISIT_HOURS = 24.0  # a service dated this much before its visit is an entry mistake
MAX_FUTURE_DAYS = 1.0
FILE_CHECK_COLUMNS = (
    "chk_missing_field", "chk_bad_quantity", "chk_bad_amount", "chk_date_inconsistent", "chk_icd_format_invalid",
)


def _blank(values: pd.Series) -> pd.Series:
    return values.isna() | values.astype("string").str.strip().eq("").fillna(True)


def add_file_checks(clean: pd.DataFrame, today: pd.Timestamp | None = None) -> pd.DataFrame:
    """Copy of `clean` plus FILE_CHECK_COLUMNS. A column the frame lacks counts as missing, never as an error."""
    out = clean.copy()
    index = out.index
    today = pd.Timestamp.now().normalize() if today is None else pd.Timestamp(today)

    def column(name: str) -> pd.Series:
        return out[name] if name in out.columns else pd.Series(pd.NA, index=index, dtype="object")

    missing = pd.Series(False, index=index)
    for name in REQUIRED_TEXT:
        missing |= _blank(column(name))
    for name in REQUIRED_NUMBERS:
        missing |= pd.to_numeric(column(name), errors="coerce").isna()
    missing |= column("event_dt").isna()
    qty = pd.to_numeric(column("request_qty"), errors="coerce")
    amount = pd.to_numeric(column("request_amount"), errors="coerce")
    hours = pd.to_numeric(column("visit_to_request_hours"), errors="coerce")
    event = pd.to_datetime(column("event_dt"), errors="coerce")
    has_icd = column("has_icd").fillna(False).astype(bool)
    icd_ok = column("icd_format_ok").fillna(True).astype(bool)
    out["chk_missing_field"] = missing
    out["chk_bad_quantity"] = (qty <= 0).fillna(False)
    out["chk_bad_amount"] = (amount < 0).fillna(False)
    out["chk_date_inconsistent"] = ((hours < -MAX_SERVICE_BEFORE_VISIT_HOURS) | (event > today + pd.Timedelta(days=MAX_FUTURE_DAYS))).fillna(False)
    out["chk_icd_format_invalid"] = has_icd & ~icd_ok
    for name in FILE_CHECK_COLUMNS:
        out[name] = out[name].astype(bool)
    return out
