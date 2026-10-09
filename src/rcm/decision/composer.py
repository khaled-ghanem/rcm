"""Combine model probabilities, the alert policy and rules into one traffic light per line."""

from __future__ import annotations

import pandas as pd

from rcm.rules.engine import ACTION_HARD, RuleSet

GREEN, YELLOW, RED, GREY = "green", "yellow", "red", "grey"
HIGH, MEDIUM, LOW = "high", "medium", "low"
CONFIDENCE_BAND = (0.5, 1.5)


def _confidence(row_p: float, p_min: float, model_used: str, quality: str) -> str:
    if model_used != "full" or quality != "ok":
        return LOW
    low, high = CONFIDENCE_BAND
    return HIGH if (row_p < low * p_min or row_p >= high * p_min) else MEDIUM


def compose(
    predictions: pd.DataFrame, alert: pd.Series, fired: pd.DataFrame, ruleset: RuleSet, p_cut_min: dict[str, float]
) -> pd.DataFrame:
    """Return light, confidence, rules_fired (list of rule ids) per line, aligned with `predictions`."""
    by_id = ruleset.by_id()
    hard_ids = [i for i, r in by_id.items() if r.action == ACTION_HARD and i in fired.columns]
    any_hard = fired[hard_ids].any(axis=1) if hard_ids else pd.Series(False, index=predictions.index)
    any_rule = fired.any(axis=1) if fired.shape[1] else pd.Series(False, index=predictions.index)
    light = pd.Series(GREEN, index=predictions.index)
    light[alert.reindex(predictions.index).fillna(False) | any_rule] = YELLOW
    light[any_hard] = RED
    rules_fired = [
        [c for c in fired.columns if fired.at[idx, c]] if fired.shape[1] else [] for idx in predictions.index
    ]
    confidence = [
        _confidence(p, p_cut_min.get(m, 1.0), m, q)
        for p, m, q in zip(predictions["p_cut"], predictions["model_used"], predictions["clinical_quality"], strict=True)
    ]
    return pd.DataFrame(
        {"light": light, "confidence": confidence, "rules_fired": pd.Series(rules_fired, index=predictions.index)},
        index=predictions.index,
    )
