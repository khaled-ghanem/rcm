"""Test a rule on history before it reaches anyone.

History = labelled lines the model never trained on (the `valid` months of the cleaned export), prepared exactly like
an upload (file checks, repeat features), plus what the lights already flag on them without any rule: the model's
alerts (after the outlier penalty, on lines the model can assess) and implausible values. Building it scores every line,
so that part is cached on disk per (history file, model version); the lines themselves are cached in memory.

A measurement answers three questions, all on the same lines:

* how precise is the rule on its own (support, precision, lift, Wilson lower bound)?
* how much does it add to what is flagged already (lines it would add, and how often those were really cut)?
* what would the team see (share of lines flagged and precision of the flags) with the rule as a warning or as a note?

The baseline is the flags without the rule plus every OTHER active soft/hard rule of the tenant, which is what the
composer would show.
"""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from rcm.data.file_checks import add_file_checks
from rcm.data.member_key import add_repeat_features
from rcm.data.national_checks import add_national_checks
from rcm.data.schema import OUTCOME_PARTIAL, OUTCOME_REJECTED, SPLIT_VALID
from rcm.logging import get_logger
from rcm.models.reference import apply_outlier_penalty
from rcm.rules.engine import Rule, RuleSet, meets_hard_bar
from rcm.rules.mining import rule_stats

log = get_logger(__name__)

HISTORY_DROP = ("chief_complains", "rejection_reason_norm", "remarks_norm", "reason_text", "age_text", "grade_text")
MIN_ADDED_LIFT = 1.5  # a warning must add lines that are cut at least this many times the base rate
MIN_GROUP_LINES = 200  # a payer or department needs this many fired lines to be shown in the breakdown
TOP_GROUPS = 8
CUT_OUTCOMES = (OUTCOME_REJECTED, OUTCOME_PARTIAL)
VERDICT_NEVER, VERDICT_REDUNDANT, VERDICT_NOTE, VERDICT_WARNING, VERDICT_HARD = (
    "never_fires", "redundant", "note_only", "warning_ok", "hard_eligible",
)


class HistoryUnavailable(RuntimeError):
    """There is no labelled history to measure on. The message is safe to show."""


@dataclass
class History:
    frame: pd.DataFrame  # prepared lines, RangeIndex
    y: np.ndarray  # True where the payer cut the line
    flagged: np.ndarray  # yellow or red without any rule
    months: list[str]

    @property
    def label(self) -> str:
        span = f"{self.months[0]} .. {self.months[-1]}" if self.months else "-"
        return f"{len(self.y):,} lines, {span}"


def read_history_lines(path: str | Path) -> pd.DataFrame:
    """Eligible lines of the `valid` split of a cleaned export (parquet or csv), without the bulky free-text columns."""
    path = Path(path)
    if not path.exists():
        raise HistoryUnavailable("No labelled history is available for this tenant yet.")
    if path.suffix.lower() == ".parquet":
        import pyarrow.parquet as pq

        columns = [c for c in pq.read_schema(path).names if c not in HISTORY_DROP]
        frame = pd.read_parquet(path, columns=columns, filters=[("split", "==", SPLIT_VALID)])
    else:
        frame = pd.read_csv(path, usecols=lambda c: c not in HISTORY_DROP)
        frame = frame[frame["split"].eq(SPLIT_VALID)]
    if "train_eligible" in frame.columns:
        frame = frame[frame["train_eligible"].astype(bool)]
    for column in ("event_dt", "service_dt", "visit_dt"):
        if column in frame.columns:
            frame[column] = pd.to_datetime(frame[column], errors="coerce")
    frame = frame.reset_index(drop=True)
    if frame.empty:
        raise HistoryUnavailable("The history has no labelled lines in its validation months.")
    return frame


def prepare_lines(clean: pd.DataFrame) -> pd.DataFrame:
    """The columns rules read at serving time (file and national checks, repeat features), on history lines. Payer
    thresholds are tenant settings, not history, so `pa_not_required` never fires here (it is an info rule)."""
    return add_repeat_features(add_national_checks(add_file_checks(clean)))


def model_flags(service, frame: pd.DataFrame) -> np.ndarray:
    """What the light already flags without any rule: alerts on assessable lines, and implausible values."""
    index = frame.index
    checks = service.reference.check(frame) if service.reference is not None else None
    outlier = checks["outlier_any"] if checks is not None else pd.Series(False, index=index)
    unassessable = (checks["novel_service"] | checks["novel_payer"]) if checks is not None else pd.Series(False, index=index)
    predictions = apply_outlier_penalty(service.predictor.predict_frame(frame), outlier, service.outlier_cut_boost)
    alert = service.predictor.alert_flags(frame, predictions)
    return ((alert & ~unassessable) | outlier).to_numpy(dtype=bool)


def _share(part: float, whole: float) -> float | None:
    return float(part / whole) if whole else None


def _scenario(flagged: np.ndarray, y: np.ndarray) -> dict[str, Any]:
    n = int(flagged.sum())
    return {"alerted_lines": n, "alert_share": _share(n, len(y)), "alert_precision": _share(int(y[flagged].sum()), n)}


def _groups(frame: pd.DataFrame, column: str, mask: np.ndarray, y: np.ndarray, base_rate: float) -> list[dict[str, Any]]:
    if column not in frame.columns or not mask.any():
        return []
    table = pd.DataFrame({"g": frame.loc[mask, column].astype(str).to_numpy(), "y": y[mask]}).groupby("g")["y"].agg(["size", "sum"])
    table = table[table["size"] >= MIN_GROUP_LINES].sort_values("size", ascending=False).head(TOP_GROUPS)
    return [
        {"name": str(name), "lines": int(r["size"]), "precision": float(r["sum"] / r["size"]),
         "lift": float(r["sum"] / r["size"] / base_rate) if base_rate else None}
        for name, r in table.iterrows()
    ]


def verdict(stats: dict[str, Any]) -> str:
    if stats["support"] == 0:
        return VERDICT_NEVER
    if meets_hard_bar(stats):
        return VERDICT_HARD
    added = stats["added"]
    if added["lines"] == 0:
        return VERDICT_REDUNDANT
    if added["lift"] is not None and added["lift"] >= MIN_ADDED_LIFT:
        return VERDICT_WARNING
    return VERDICT_NOTE


def measure_rule(rule: Rule, history: History, others: RuleSet) -> dict[str, Any]:
    """Every number of the module docstring, as a JSON-ready dict. `others` are the tenant's active rules."""
    frame, y = history.frame, history.y
    mask = RuleSet([replace(rule, enabled=True)]).evaluate(frame)[rule.id].to_numpy(dtype=bool)
    base = history.flagged.copy()
    light_others = [r for r in others.rules if r.affects_light and r.id != rule.id]
    if light_others:
        base |= RuleSet(light_others).evaluate(frame).any(axis=1).to_numpy(dtype=bool)
    core = rule_stats(pd.Series(mask), pd.Series(y.astype(int)))
    base_rate = core["base_rate"]
    added, overlap = mask & ~base, mask & base
    added_precision = _share(int(y[added].sum()), int(added.sum()))
    stats: dict[str, Any] = {
        **{k: float(v) if isinstance(v, float) else v for k, v in core.items()},
        "share": _share(int(mask.sum()), len(y)),
        "overlap": {"lines": int(overlap.sum()), "precision": _share(int(y[overlap].sum()), int(overlap.sum()))},
        "added": {"lines": int(added.sum()), "precision": added_precision,
                  "lift": (added_precision / base_rate) if added_precision is not None and base_rate else None},
        "simulation": {
            "current": _scenario(base, y),
            "warning": _scenario(base | mask, y),
            "note": {**_scenario(base, y), "noted_share": _share(int(mask.sum()), len(y))},
        },
        "by_payer": _groups(frame, "payer", mask, y, base_rate),
        "by_department": _groups(frame, "department", mask, y, base_rate),
        "history": {"lines": int(len(y)), "months": history.months, "label": history.label},
    }
    stats["verdict"] = verdict(stats)
    return stats


def _signature(path: Path) -> str:
    status = path.stat()
    return hashlib.sha256(f"{path.resolve()}|{status.st_size}|{status.st_mtime_ns}".encode()).hexdigest()[:16]


class RuleMeasurer:
    """Builds and caches the history once, then measures any number of rules on it."""

    def __init__(self, history_path: str | Path | None, cache_dir: str | Path) -> None:
        self.history_path = Path(history_path) if history_path else None
        self.cache_dir = Path(cache_dir)
        self._lock = threading.Lock()
        self._history: tuple[str, History] | None = None

    def history(self, service) -> History:
        if self.history_path is None:
            raise HistoryUnavailable("No labelled history is configured (RCM_HISTORY_PATH).")
        if not self.history_path.exists():
            raise HistoryUnavailable("No labelled history is available for this tenant yet.")
        key = f"{_signature(self.history_path)}_{service.model_info.version}"
        with self._lock:
            if self._history is not None and self._history[0] == key:
                return self._history[1]
            lines = prepare_lines(read_history_lines(self.history_path))
            y = lines["outcome"].isin(CUT_OUTCOMES).to_numpy(dtype=bool)
            flagged = self._cached_flags(key, service, lines)
            months = sorted(str(m) for m in lines["event_month"].dropna().unique()) if "event_month" in lines else []
            history = History(frame=lines, y=y, flagged=flagged, months=months)
            self._history = (key, history)
            log.info("rule history ready: %s", history.label)
            return history

    def _cached_flags(self, key: str, service, lines: pd.DataFrame) -> np.ndarray:
        path = self.cache_dir / f"history_flags_{key}.npy"
        meta = path.with_suffix(".json")
        if path.exists() and meta.exists() and json.loads(meta.read_text("utf-8")).get("rows") == len(lines):
            return np.load(path)
        flagged = model_flags(service, lines)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        np.save(path, flagged)
        meta.write_text(json.dumps({"rows": int(len(lines))}), "utf-8")
        return flagged

    def measure(self, service, rule: Rule, others: RuleSet) -> dict[str, Any]:
        return measure_rule(rule, self.history(service), others)
