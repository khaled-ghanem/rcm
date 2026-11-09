"""Cost-aware alert policy. Thresholds are chosen on calibration data only, never on valid."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

from rcm.logging import get_logger

log = get_logger("thresholds")

PAYER_MIN_LINES = 1000  # a payer needs this many calibration lines before it gets a threshold of its own
NEVER_ALERT = 1.01


@dataclass(frozen=True)
class CostConfig:
    alert_cost_sar: float = 5.0
    recovery_rate: float = 0.5
    min_precision_yellow: float = 0.6
    max_alert_share: float = 0.25
    amount_floor_sar: float = 0.0

    @classmethod
    def from_yaml(cls, path: str | Path) -> CostConfig:
        return cls(**yaml.safe_load(Path(path).read_text(encoding="utf-8")))

    def to_dict(self) -> dict[str, float]:
        return asdict(self)


def _clean_amounts(amounts: np.ndarray) -> np.ndarray:
    return np.nan_to_num(np.asarray(amounts, dtype=float), nan=0.0)


def _cap_threshold(p: np.ndarray, max_share: float) -> float:
    """Smallest score whose alert set (score >= t) is at most `max_share` of the lines."""
    if max_share >= 1.0:
        return 0.0
    for value in np.unique(p):
        if float(np.mean(p >= value)) <= max_share:
            return float(value)
    return 1.01


def choose_p_cut_min(y_calib: np.ndarray, p_calib: np.ndarray, cfg: CostConfig) -> float:
    """Alert threshold chosen on calibration data only.

    The larger of two limits: the smallest score that still reaches the precision floor, and the
    smallest score that keeps the alerted share of lines under `max_alert_share`.
    Returns 1.01 (never alert) when no threshold reaches the precision floor.
    """
    y, p = np.asarray(y_calib, dtype=float), np.asarray(p_calib, dtype=float)
    if len(y) == 0:
        return 1.01
    order = np.argsort(-p, kind="stable")
    precision = np.cumsum(y[order]) / np.arange(1, len(y) + 1)
    p_sorted = p[order]
    ends_tie_group = np.append(p_sorted[1:] != p_sorted[:-1], True)
    ok = np.flatnonzero((precision >= cfg.min_precision_yellow) & ends_tie_group)
    if len(ok) == 0:
        return 1.01
    by_precision = float(p_sorted[int(np.max(ok))])
    return max(by_precision, _cap_threshold(p, cfg.max_alert_share))


def choose_payer_p_cut_min(
    payers: pd.Series, y_calib: np.ndarray, p_calib: np.ndarray, global_min: float, cfg: CostConfig,
    min_lines: int = PAYER_MIN_LINES,
) -> dict[str, float]:
    """Stricter alert thresholds for the payers on which the global threshold does not reach the precision floor.

    Only payers with at least `min_lines` calibration lines get one: a threshold fitted on a few hundred lines is
    noise. A payer threshold is never looser than the global one (`max`), so this can only remove alerts, and it is
    chosen without the alert-share cap because the cap is a property of the whole file, not of one payer.
    A payer that never reaches the precision floor gets NEVER_ALERT: its lines are not alerted at all.
    Payers whose threshold would equal the global one are left out.
    """
    y, p = np.asarray(y_calib, dtype=float), np.asarray(p_calib, dtype=float)
    keys = payers.astype(str).to_numpy()
    uncapped = replace(cfg, max_alert_share=1.0)
    out: dict[str, float] = {}
    for payer in np.unique(keys):
        mask = keys == payer
        if int(mask.sum()) < min_lines:
            log.info("payer %s has %d calibration lines (< %d): global threshold kept", payer, int(mask.sum()), min_lines)
            continue
        value = max(global_min, choose_p_cut_min(y[mask], p[mask], uncapped))
        if value > global_min:
            out[str(payer)] = float(value)
    return out


def per_line_p_cut_min(payers: pd.Series | None, global_min: float, payer_min: Mapping[str, float] | None) -> np.ndarray | float:
    """The threshold of every line: its payer's if it has one, else the global one."""
    if payers is None or not payer_min:
        return global_min
    return payers.astype(str).map(payer_min).fillna(global_min).to_numpy(dtype=float)


def should_alert(p_cut: np.ndarray, amounts: np.ndarray, p_cut_min: float | np.ndarray, cfg: CostConfig) -> np.ndarray:
    p = np.asarray(p_cut, dtype=float)
    amt = _clean_amounts(amounts)
    benefit = cfg.recovery_rate * p * amt
    return (p >= p_cut_min) & (benefit > cfg.alert_cost_sar) & (amt >= cfg.amount_floor_sar)


def choose_thresholds(
    y_calib: np.ndarray, p_calib: np.ndarray, cfg: CostConfig, payers: pd.Series | None = None
) -> dict[str, Any]:
    global_min = choose_p_cut_min(y_calib, p_calib, cfg)
    thresholds: dict[str, Any] = {
        "p_cut_min": global_min,
        "benefit_rule": "alert if recovery_rate * p_cut * amount > alert_cost_sar and p_cut >= p_cut_min "
                        "(payer_p_cut_min replaces p_cut_min for the payers listed there)",
        "payer_p_cut_min": {},
    }
    if payers is not None:
        thresholds["payer_p_cut_min"] = choose_payer_p_cut_min(payers, y_calib, p_calib, global_min, cfg)
    return thresholds


def evaluate_policy(
    y: np.ndarray, p_cut: np.ndarray, amounts: np.ndarray, cfg: CostConfig, thresholds: Mapping[str, Any],
    payers: pd.Series | None = None,
) -> dict[str, float]:
    y_, amt = np.asarray(y, dtype=float), _clean_amounts(amounts)
    n = len(y_)
    if n == 0:
        return {k: float("nan") for k in ("alerts_per_1000", "precision", "recall", "money_share", "net_benefit_per_1000")}
    line_min = per_line_p_cut_min(payers, float(thresholds["p_cut_min"]), thresholds.get("payer_p_cut_min"))
    alert = should_alert(p_cut, amt, line_min, cfg)
    n_alert = int(alert.sum())
    cut_money = float((amt * y_).sum())
    benefit = cfg.recovery_rate * float((np.asarray(p_cut, dtype=float) * amt)[alert].sum())
    return {
        "alerts_per_1000": 1000.0 * n_alert / n,
        "precision": float(y_[alert].mean()) if n_alert else float("nan"),
        "recall": float(y_[alert].sum() / y_.sum()) if y_.sum() else float("nan"),
        "money_share": float((amt * y_)[alert].sum() / cut_money) if cut_money else float("nan"),
        "net_benefit_per_1000": 1000.0 * (benefit - cfg.alert_cost_sar * n_alert) / n,
    }
