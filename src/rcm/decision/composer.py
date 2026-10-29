"""Combine model probabilities, the alert policy and rules into one traffic light per line."""

from __future__ import annotations

import numpy as np
import pandas as pd

from rcm.rules.engine import ACTION_HARD, RuleSet

GREEN, YELLOW, RED, GREY = "green", "yellow", "red", "grey"
HIGH, MEDIUM, LOW = "high", "medium", "low"
CONFIDENCE_BAND = (0.5, 1.5)
BORDERLINE_MARGIN = 0.05  # a line within this distance of the model's alert threshold is "borderline"
ASSESSED, NOT_ASSESSED = "scored", "not_assessed"
# A payer or service the model never saw is scored as OTHER, so any number would be a guess.
UNASSESSABLE_FLAGS = ("novel_service", "novel_payer")
# Hospital-internal payers are not scored (the model never trained on them). Their line is green, unless that payer was
# approved less often than this in the past, or a rule or an implausible value says otherwise.
INTERNAL_MIN_APPROVAL = 0.90


def _confidence(row_p: float, p_min: float, model_used: str, quality: str) -> str:
    if model_used != "full" or quality != "ok":
        return LOW
    low, high = CONFIDENCE_BAND
    return HIGH if (row_p < low * p_min or row_p >= high * p_min) else MEDIUM


def _flag(checks: pd.DataFrame | None, column: str, index: pd.Index) -> pd.Series:
    if checks is None or column not in checks:
        return pd.Series(False, index=index)
    return checks[column].reindex(index).fillna(False).astype(bool)


def compose(
    predictions: pd.DataFrame,
    alert: pd.Series,
    fired: pd.DataFrame,
    ruleset: RuleSet,
    p_cut_min: dict[str, float],
    checks: pd.DataFrame | None = None,
    line_p_cut_min: pd.Series | None = None,
    internal: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Return light, confidence, rules_fired, borderline and assessment per line, aligned with `predictions`.

    `checks` (see reference.py) adds three things: an implausible value makes the line at least yellow,
    an unseen payer/department/service caps the confidence at low, and an unseen payer or service makes
    the line "not assessed": grey when nothing else flags it, and no probability is shown either way.
    A line the model cannot judge is always marked "not_assessed" (its probabilities are not shown), but a
    fired rule or an implausible value still sets its light, since neither needs the model.
    A line whose p_cut is within BORDERLINE_MARGIN of its model's threshold is marked borderline: the
    light itself is unchanged, the flag only tells the reader that a small change could flip it.
    "Rule" above means a soft or hard rule; an info rule only appears in `rules_fired`.
    """
    by_id = ruleset.by_id()
    hard_ids = [i for i, r in by_id.items() if r.action == ACTION_HARD and i in fired.columns]
    any_hard = fired[hard_ids].any(axis=1) if hard_ids else pd.Series(False, index=predictions.index)
    # An "info" rule is listed with the line but never changes its light, its borderline flag or its assessment.
    light_ids = [i for i in fired.columns if i in by_id and by_id[i].affects_light]
    any_rule = fired[light_ids].any(axis=1) if light_ids else pd.Series(False, index=predictions.index)
    light = pd.Series(GREEN, index=predictions.index)
    outlier = _flag(checks, "outlier_any", predictions.index)
    novel = _flag(checks, "novel_any", predictions.index)
    light[alert.reindex(predictions.index).fillna(False) | any_rule | outlier] = YELLOW
    unassessable = pd.Series(False, index=predictions.index)
    for column in UNASSESSABLE_FLAGS:
        unassessable |= _flag(checks, column, predictions.index)
    is_internal = pd.Series(False, index=predictions.index)
    approval = pd.Series(np.nan, index=predictions.index, dtype=float)
    if internal is not None:
        is_internal = internal["is_internal"].reindex(predictions.index).fillna(False).astype(bool)
        approval = internal["approval_rate"].reindex(predictions.index).astype(float)
    unassessable |= is_internal  # the model has nothing to say about an internal account
    light[unassessable & ~any_rule & ~outlier] = GREY  # a rule or an implausible value still speaks for itself
    low_approval = is_internal & (approval < INTERNAL_MIN_APPROVAL)
    light[is_internal & ~any_rule & ~outlier] = GREEN
    light[low_approval & ~any_rule & ~outlier] = YELLOW
    light[any_hard] = RED
    p_min = predictions["model_used"].map(p_cut_min).astype(float)
    if line_p_cut_min is not None:  # payer-specific thresholds replace the model-wide one line by line
        p_min = line_p_cut_min.reindex(predictions.index).astype(float).fillna(p_min)
    near = (predictions["p_cut"].astype(float) - p_min).abs() <= BORDERLINE_MARGIN
    can_alert = p_min <= 1.0  # a threshold above 1 means "never alert": nothing can be close to it
    borderline = near.fillna(False) & can_alert & ~any_rule & ~outlier & ~unassessable
    rules_fired = [
        [c for c in fired.columns if fired.at[idx, c]] if fired.shape[1] else [] for idx in predictions.index
    ]
    confidence = [
        LOW if is_novel else _confidence(p, threshold if threshold == threshold else p_cut_min.get(m, 1.0), m, q)
        for p, m, q, is_novel, threshold in zip(
            predictions["p_cut"], predictions["model_used"], predictions["clinical_quality"], novel, p_min, strict=True
        )
    ]
    return pd.DataFrame(
        {
            "light": light, "confidence": confidence, "rules_fired": pd.Series(rules_fired, index=predictions.index),
            "borderline": borderline.astype(bool),
            "assessment": pd.Series(NOT_ASSESSED, index=predictions.index).where(unassessable, ASSESSED),
            "internal_account": is_internal, "internal_approval_rate": approval.where(is_internal),
        },
        index=predictions.index,
    )
