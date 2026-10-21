"""Alert-threshold trade-off table: for a few precision targets, what a stricter or looser threshold would cost and give.

Thresholds are chosen on calibration data only. The table then reports what that threshold does on data the
threshold never saw. Nothing is retrained and nothing is changed in production: a person reads the table and picks.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from rcm.models.thresholds import CostConfig, choose_p_cut_min, evaluate_policy

DEFAULT_TARGETS = (0.65, 0.70, 0.75)


@dataclass(frozen=True)
class Slice:
    """Labels, calibrated probabilities and amounts of the lines one model scores."""

    y: np.ndarray
    p: np.ndarray
    amount: np.ndarray

    def __post_init__(self) -> None:
        if not (len(self.y) == len(self.p) == len(self.amount)):
            raise ValueError("y, p and amount must have the same length")


def tradeoff_table(
    calib: Slice, evaluation: dict[str, Slice], cfg: CostConfig, targets: tuple[float, ...] = DEFAULT_TARGETS
) -> list[dict[str, Any]]:
    """One row per (precision target, evaluation partition).

    `p_cut_min` is the smallest score reaching the target precision on `calib` (and the alert-share cap of `cfg`).
    A target the calibration data cannot reach gives p_cut_min 1.01, so nothing is alerted and precision is NaN.
    """
    rows: list[dict[str, Any]] = []
    for target in targets:
        target_cfg = replace(cfg, min_precision_yellow=float(target))
        p_min = choose_p_cut_min(calib.y, calib.p, target_cfg)
        for name, part in evaluation.items():
            policy = evaluate_policy(part.y, part.p, part.amount, target_cfg, {"p_cut_min": p_min})
            rows.append({"target_precision": target, "partition": name, "p_cut_min": p_min, "n": int(len(part.y)), **policy})
    return rows


def render_tradeoff(rows: list[dict[str, Any]], model_name: str, cfg: CostConfig) -> str:
    def fmt(v: Any, pct: bool = False) -> str:
        if isinstance(v, float):
            if np.isnan(v):
                return "-"
            return f"{v:.1%}" if pct else f"{v:,.2f}"
        return str(v)

    out = [
        f"# Alert threshold trade-off: {model_name}\n",
        f"Cost settings: alert cost {cfg.alert_cost_sar} SAR, recovery rate {cfg.recovery_rate}, alert-share cap "
        f"{cfg.max_alert_share:.0%}. Thresholds are chosen on calibration data, then measured on data they never saw.\n",
        "A stricter target gives fewer, more reliable alerts and catches less. Net benefit is the expected money "
        "recovered minus the cost of the reviews, per 1000 lines.\n",
        "| target precision | partition | lines | p_cut_min | precision | recall | alerts / 1000 | money share | net benefit / 1000 (SAR) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        out.append(
            f"| {r['target_precision']:.2f} | {r['partition']} | {r['n']:,} | {fmt(float(r['p_cut_min']))} | "
            f"{fmt(r['precision'], True)} | {fmt(r['recall'], True)} | {fmt(r['alerts_per_1000'])} | "
            f"{fmt(r['money_share'], True)} | {fmt(r['net_benefit_per_1000'])} |"
        )
    out.append("\nA p_cut_min of 1.01 means the calibration data never reached that precision: nothing would be alerted.\n")
    return "\n".join(out)
