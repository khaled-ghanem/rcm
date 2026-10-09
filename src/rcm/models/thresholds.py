"""Cost-aware alert policy. Thresholds are chosen on calibration data only, never on valid."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import yaml


@dataclass(frozen=True)
class CostConfig:
    alert_cost_sar: float = 5.0
    recovery_rate: float = 0.5
    min_precision_yellow: float = 0.5
    amount_floor_sar: float = 0.0

    @classmethod
    def from_yaml(cls, path: str | Path) -> CostConfig:
        return cls(**yaml.safe_load(Path(path).read_text(encoding="utf-8")))

    def to_dict(self) -> dict[str, float]:
        return asdict(self)


def _clean_amounts(amounts: np.ndarray) -> np.ndarray:
    return np.nan_to_num(np.asarray(amounts, dtype=float), nan=0.0)


def choose_p_cut_min(y_calib: np.ndarray, p_calib: np.ndarray, cfg: CostConfig) -> float:
    """Smallest score whose alert set (score >= t) reaches the precision floor on calibration data.

    Returns 1.01 (never alert) when no threshold reaches the floor.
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
    # largest alert set that still meets the precision floor; the threshold is its lowest score
    return float(p_sorted[ok.max()])


def should_alert(p_cut: np.ndarray, amounts: np.ndarray, p_cut_min: float, cfg: CostConfig) -> np.ndarray:
    p = np.asarray(p_cut, dtype=float)
    amt = _clean_amounts(amounts)
    benefit = cfg.recovery_rate * p * amt
    return (p >= p_cut_min) & (benefit > cfg.alert_cost_sar) & (amt >= cfg.amount_floor_sar)


def choose_thresholds(y_calib: np.ndarray, p_calib: np.ndarray, cfg: CostConfig) -> dict[str, float | str]:
    return {
        "p_cut_min": choose_p_cut_min(y_calib, p_calib, cfg),
        "benefit_rule": "alert if recovery_rate * p_cut * amount > alert_cost_sar and p_cut >= p_cut_min",
    }


def evaluate_policy(
    y: np.ndarray, p_cut: np.ndarray, amounts: np.ndarray, cfg: CostConfig, thresholds: dict[str, float | str]
) -> dict[str, float]:
    y_, amt = np.asarray(y, dtype=float), _clean_amounts(amounts)
    n = len(y_)
    if n == 0:
        return {k: float("nan") for k in ("alerts_per_1000", "precision", "recall", "money_share", "net_benefit_per_1000")}
    alert = should_alert(p_cut, amt, float(thresholds["p_cut_min"]), cfg)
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
