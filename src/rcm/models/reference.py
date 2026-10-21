"""Reference profile: what the training data looked like, used at inference to flag the unfamiliar.

Two kinds of checks, both label-free and both advisory:

* novelty: a payer, department or service name that never (or almost never) appeared in training.
  The model treats such a value as OTHER, so the score is weaker; the user is told and offered
  "did you mean" suggestions. Nothing is ever mapped automatically.
* implausibility: a unit price, quantity or amount far above what the training data contains for the
  same service. A line like this is likely a data-entry error and is likely to be cut, so the
  approval probability is lowered (see `apply_outlier_penalty`).
"""

from __future__ import annotations

import difflib
import json
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from rcm.features.blocks.common import safe_divide

# check name -> column of the cleaned frame that holds the name
NAME_FIELDS: dict[str, str] = {"payer": "payer", "department": "department", "service": "service_key"}
MIN_KNOWN_COUNT = 5  # a name seen fewer times than this in training counts as unseen
MIN_SERVICE_ROWS = 200  # per-service limits need this many training rows, else the global limit is used
LIMIT_QUANTILE = 0.999
DEFAULT_AMOUNT_CAP_SAR = 150_000.0
DEFAULT_OUTLIER_CUT_BOOST = 0.25
SUGGESTION_CUTOFF = 0.8
MAX_SUGGESTIONS = 3
MIN_INTERNAL_LINES = 50

NOVEL_COLUMNS = tuple(f"novel_{f}" for f in NAME_FIELDS)
OUTLIER_COLUMNS = ("implausible_unit_price", "implausible_qty", "implausible_amount")
CHECK_COLUMNS = (*NOVEL_COLUMNS, *OUTLIER_COLUMNS, "novel_any", "outlier_any")


def _present(values: pd.Series) -> pd.Series:
    """True where a name was actually given: not missing and not blank (the cleaner turns missing text into '')."""
    return values.notna() & values.astype("string").str.strip().ne("").fillna(False)


def _empty_checks(index: pd.Index) -> pd.DataFrame:
    return pd.DataFrame({c: pd.Series(False, index=index, dtype=bool) for c in CHECK_COLUMNS})


@dataclass
class ReferenceProfile:
    known: dict[str, list[str]] = field(default_factory=dict)
    unit_price_limit: dict[str, float] = field(default_factory=dict)
    qty_limit: dict[str, float] = field(default_factory=dict)
    global_unit_price_limit: float = float("inf")
    global_qty_limit: float = float("inf")
    amount_cap: float = DEFAULT_AMOUNT_CAP_SAR
    # service name -> its most frequent service category. Used by the entry form to pre-fill the category.
    # Profiles saved before this field existed load with an empty map (the form then asks for the category).
    service_category: dict[str, str] = field(default_factory=dict)
    # Hospital-internal payers (expense, direct, charity ...) are not insurance claims and are never trained on. What
    # we keep is how their lines were really settled, so a file can say "approved 93% of the time" instead of "unknown".
    # payer -> {"n": lines, "approval_rate": share approved}. Profiles saved before this field load with an empty map.
    internal_payers: dict[str, dict[str, float]] = field(default_factory=dict)

    # ---- fit ---------------------------------------------------------------------------
    @classmethod
    def fit(
        cls, frame: pd.DataFrame, amount_cap: float = DEFAULT_AMOUNT_CAP_SAR,
        internal_payers: dict[str, dict[str, float]] | None = None,
    ) -> ReferenceProfile:
        known = {}
        for name, column in NAME_FIELDS.items():
            names = frame[column]
            counts = names[_present(names)].astype(str).value_counts()
            known[name] = sorted(counts.index[counts >= MIN_KNOWN_COUNT])
        qty = pd.to_numeric(frame["request_qty"], errors="coerce")
        unit = safe_divide(pd.to_numeric(frame["request_amount"], errors="coerce"), qty)
        table = pd.DataFrame({"s": frame["service_key"].astype(str), "u": unit, "q": qty}).dropna(subset=["u", "q"])
        grouped = table.groupby("s")
        big = grouped.size() >= MIN_SERVICE_ROWS
        unit_limit = grouped["u"].quantile(LIMIT_QUANTILE)[big]
        qty_limit = grouped["q"].quantile(LIMIT_QUANTILE)[big]
        return cls(
            known=known,
            service_category=_top_category_per_service(frame, set(known["service"])),
            unit_price_limit={k: float(v) for k, v in unit_limit.items()},
            qty_limit={k: float(v) for k, v in qty_limit.items()},
            global_unit_price_limit=float(table["u"].quantile(LIMIT_QUANTILE)) if len(table) else float("inf"),
            global_qty_limit=float(table["q"].quantile(LIMIT_QUANTILE)) if len(table) else float("inf"),
            amount_cap=float(amount_cap), internal_payers=dict(internal_payers or {}),
        )

    # ---- checks ------------------------------------------------------------------------
    def check(self, frame: pd.DataFrame) -> pd.DataFrame:
        """Boolean flags per line (see CHECK_COLUMNS). Missing values are never flagged."""
        if len(frame) == 0:
            return _empty_checks(frame.index)
        out = pd.DataFrame(index=frame.index)
        for name, column in NAME_FIELDS.items():
            values = frame[column]
            known = set(self.known.get(name, []))
            out[f"novel_{name}"] = (_present(values) & ~values.astype("string").isin(known)).astype(bool)
        service = frame["service_key"].astype(str)
        qty = pd.to_numeric(frame["request_qty"], errors="coerce")
        amount = pd.to_numeric(frame["request_amount"], errors="coerce")
        unit = safe_divide(amount, qty)
        unit_limit = service.map(self.unit_price_limit).fillna(self.global_unit_price_limit)
        qty_limit = service.map(self.qty_limit).fillna(self.global_qty_limit)
        out["implausible_unit_price"] = (unit > unit_limit).fillna(False).astype(bool)
        out["implausible_qty"] = (qty > qty_limit).fillna(False).astype(bool)
        out["implausible_amount"] = (amount > self.amount_cap).fillna(False).astype(bool)
        out["novel_any"] = out[list(NOVEL_COLUMNS)].any(axis=1)
        out["outlier_any"] = out[list(OUTLIER_COLUMNS)].any(axis=1)
        return out[list(CHECK_COLUMNS)]

    def suggest(self, name: str, value: str) -> list[str]:
        """Known names that look like `value`. Suggestions only; the caller never applies them."""
        return difflib.get_close_matches(str(value), self.known.get(name, []), n=MAX_SUGGESTIONS, cutoff=SUGGESTION_CUTOFF)

    # ---- persistence -------------------------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        return {
            "known": self.known, "unit_price_limit": self.unit_price_limit, "qty_limit": self.qty_limit,
            "global_unit_price_limit": _finite_or_none(self.global_unit_price_limit),
            "global_qty_limit": _finite_or_none(self.global_qty_limit), "amount_cap": self.amount_cap,
            "service_category": self.service_category, "internal_payers": self.internal_payers,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ReferenceProfile:
        return cls(
            known={k: list(v) for k, v in data["known"].items()},
            unit_price_limit=dict(data["unit_price_limit"]), qty_limit=dict(data["qty_limit"]),
            global_unit_price_limit=_inf_if_none(data["global_unit_price_limit"]),
            global_qty_limit=_inf_if_none(data["global_qty_limit"]), amount_cap=float(data["amount_cap"]),
            service_category=dict(data.get("service_category", {})),
            internal_payers={k: dict(v) for k, v in data.get("internal_payers", {}).items()},
        )

    def dumps(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)

    @classmethod
    def loads(cls, text: str) -> ReferenceProfile:
        return cls.from_dict(json.loads(text))


def internal_payer_stats(clean: pd.DataFrame, min_lines: int = MIN_INTERNAL_LINES) -> dict[str, dict[str, float]]:
    """Per internal payer: lines with a known outcome and the share that were fully approved.

    Needs the whole cleaned frame (internal lines are excluded from the training partitions). Payers with fewer than
    `min_lines` settled lines are left out: a rate from a handful of lines would only look precise.
    """
    needed = {"payer", "payer_type", "outcome"}
    if not needed <= set(clean.columns):
        return {}
    internal = clean.loc[clean["payer_type"].eq("internal") & clean["outcome"].ne("unknown")]
    stats = internal.groupby("payer")["outcome"].agg(n="size", approved=lambda o: float(o.eq("approved").sum()))
    stats = stats[stats["n"] >= min_lines]
    return {str(p): {"n": int(r.n), "approval_rate": float(r.approved / r.n)} for p, r in stats.iterrows()}


def _top_category_per_service(frame: pd.DataFrame, services: set[str]) -> dict[str, str]:
    """Most frequent service_category per known service (ties: alphabetical, so it is deterministic)."""
    if "service_category" not in frame.columns:
        return {}
    pairs = pd.DataFrame({"s": frame["service_key"].astype(str), "c": frame["service_category"].astype(str)})
    pairs = pairs[pairs["s"].isin(services) & pairs["c"].str.strip().ne("")]
    counts = pairs.groupby(["s", "c"]).size().reset_index(name="n").sort_values(["s", "n", "c"], ascending=[True, False, True])
    return dict(zip(*counts.drop_duplicates("s")[["s", "c"]].to_numpy().T, strict=True)) if len(counts) else {}


def _finite_or_none(value: float) -> float | None:
    return float(value) if np.isfinite(value) else None


def _inf_if_none(value: float | None) -> float:
    return float("inf") if value is None else float(value)


def apply_outlier_penalty(
    predictions: pd.DataFrame, outlier: pd.Series, boost: float = DEFAULT_OUTLIER_CUT_BOOST
) -> pd.DataFrame:
    """Move `boost` of the remaining approval mass to "cut" for implausible lines.

    p_cut' = p_cut + (1 - p_cut) * boost. p_reject is kept, so p_cut' >= p_reject still holds, and
    p_partial and p_approved are recomputed from the new p_cut. This is a documented heuristic, not
    a learned effect; `flag_diagnostics` in evaluation.py reports how flagged lines really behaved.
    """
    if not 0.0 <= boost <= 1.0:
        raise ValueError("boost must be between 0 and 1")
    out = predictions.copy()
    mask = outlier.reindex(out.index).fillna(False).to_numpy(dtype=bool) & out["p_cut"].notna().to_numpy()
    if not mask.any():
        return out
    p_cut = out["p_cut"].to_numpy(dtype=float).copy()
    p_cut[mask] = p_cut[mask] + (1.0 - p_cut[mask]) * boost
    out["p_cut"] = p_cut
    out["p_partial"] = out["p_cut"] - out["p_reject"]
    out["p_approved"] = 1.0 - out["p_cut"]
    return out
