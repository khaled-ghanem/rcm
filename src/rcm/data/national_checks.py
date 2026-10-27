"""National checks every Saudi request gets, whoever the payer: does it need prior authorization, is its code valid.

* `pa_category`: the CHI prior-authorization category of the line (`rcm.world.official`), `request_pa_category` when
  any line of the request has one, `request_total` the request's total amount;
* `payer_pa_threshold`: the payer's prior-authorization threshold from the tenant's knowledge base (NaN when the admin
  has not set it), and `pa_not_required`: no line in a national category and the total under that threshold. With no
  threshold on file it stays False: "not known" never reads as "not needed";
* `sbs_code` / `chk_sbs_not_active`: a service code shaped like an SBS code, used on or after 1 January 2026, that is
  not among the active SBS V3 codes (NPHIES rejects it). Internal codes are not judged here.

Pure functions over the cleaned frame: `prepare` adds them without thresholds (the tenant is not known there), and
`score_clean` applies the tenant's thresholds before the rules run.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pandas as pd

from rcm.codes.sbs import EFFECTIVE, catalog, hyphenate
from rcm.data.membership import is_in
from rcm.world.official import pa_categories

NATIONAL_COLUMNS = ("pa_category", "request_pa_category", "request_total", "payer_pa_threshold", "pa_not_required",
                    "sbs_code", "chk_sbs_not_active")


def _column(df: pd.DataFrame, name: str, default) -> pd.Series:
    return df[name] if name in df.columns else pd.Series(default, index=df.index)


def add_national_checks(clean: pd.DataFrame, thresholds: Mapping[str, float] | None = None) -> pd.DataFrame:
    out = clean.copy()
    qty = pd.to_numeric(_column(out, "request_qty", 1), errors="coerce").fillna(1)
    category = pa_categories(_column(out, "service_name", ""), _column(out, "service_category", ""),
                             _column(out, "department", ""), qty)
    out["pa_category"] = category
    request = _column(out, "request_key", "").astype(str)
    has = category.notna()
    out["request_pa_category"] = has.groupby(request).transform("any").astype(bool)
    amount = pd.to_numeric(_column(out, "request_amount", 0), errors="coerce").fillna(0.0)
    out["request_total"] = amount.groupby(request).transform("sum").astype(float)
    codes = _column(out, "service_code", "").astype(str).map(hyphenate)
    out["sbs_code"] = codes.astype(object).where(codes.notna(), None)
    event = pd.to_datetime(_column(out, "event_dt", pd.NaT), errors="coerce")
    v3 = (event >= pd.Timestamp(EFFECTIVE)).fillna(False)
    out["chk_sbs_not_active"] = (codes.notna() & v3 & ~is_in(codes, catalog().active)).astype(bool)
    return apply_payer_thresholds(out, thresholds)


def apply_payer_thresholds(df: pd.DataFrame, thresholds: Mapping[str, float] | None) -> pd.DataFrame:
    """Set `payer_pa_threshold` and `pa_not_required` from {payer: threshold SAR} (a copy when it changes anything)."""
    payer = _column(df, "payer", "").astype(str)
    threshold = payer.map(lambda p: float(thresholds[p]) if thresholds and p in thresholds else np.nan).astype(float)
    not_needed = (~df["request_pa_category"].astype(bool)) & (df["request_total"] < threshold)
    return df.assign(payer_pa_threshold=threshold, pa_not_required=not_needed.fillna(False).astype(bool))
