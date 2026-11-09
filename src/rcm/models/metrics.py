"""Evaluation metrics. All functions tolerate degenerate input (one class, empty) by returning NaN."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, roc_auc_score

Metric = Callable[[np.ndarray, np.ndarray], float]


def _as_arrays(y: object, p: object) -> tuple[np.ndarray, np.ndarray]:
    return np.asarray(y, dtype=float), np.asarray(p, dtype=float)


def _single_class(y: np.ndarray) -> bool:
    return len(y) == 0 or y.min() == y.max()


def pr_auc(y: object, p: object) -> float:
    y_, p_ = _as_arrays(y, p)
    return float("nan") if _single_class(y_) else float(average_precision_score(y_, p_))


def roc_auc(y: object, p: object) -> float:
    y_, p_ = _as_arrays(y, p)
    return float("nan") if _single_class(y_) else float(roc_auc_score(y_, p_))


def brier(y: object, p: object) -> float:
    y_, p_ = _as_arrays(y, p)
    return float("nan") if len(y_) == 0 else float(brier_score_loss(y_, np.clip(p_, 0, 1)))


def logloss(y: object, p: object) -> float:
    y_, p_ = _as_arrays(y, p)
    return float("nan") if _single_class(y_) else float(log_loss(y_, np.clip(p_, 1e-7, 1 - 1e-7)))


def expected_calibration_error(y: object, p: object, bins: int = 10) -> float:
    y_, p_ = _as_arrays(y, p)
    if len(y_) == 0:
        return float("nan")
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p_, edges[1:-1]), 0, bins - 1)
    total = 0.0
    for b in range(bins):
        mask = idx == b
        if mask.any():
            total += mask.sum() * abs(y_[mask].mean() - p_[mask].mean())
    return float(total / len(y_))


def calibration_table(y: object, p: object, bins: int = 10) -> pd.DataFrame:
    y_, p_ = _as_arrays(y, p)
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p_, edges[1:-1]), 0, bins - 1)
    rows = [
        {"bin": b, "n": int((idx == b).sum()), "mean_pred": float(p_[idx == b].mean()), "observed": float(y_[idx == b].mean())}
        for b in range(bins) if (idx == b).any()
    ]
    return pd.DataFrame(rows, columns=["bin", "n", "mean_pred", "observed"])


def recall_at_precision(y: object, p: object, target: float) -> float:
    """Highest recall reachable while precision stays >= target; 0.0 when the target is unreachable."""
    y_, p_ = _as_arrays(y, p)
    if _single_class(y_) or y_.sum() == 0:
        return float("nan")
    order = np.argsort(-p_, kind="stable")
    ys = y_[order]
    tp = np.cumsum(ys)
    precision = tp / np.arange(1, len(ys) + 1)
    recall = tp / ys.sum()
    ok = precision >= target
    return float(np.max(recall[ok])) if ok.any() else 0.0


def threshold_at_precision(y: object, p: object, target: float) -> float:
    """Lowest score whose top-set still has precision >= target (predict positive when p >= threshold); NaN if none."""
    y_, p_ = _as_arrays(y, p)
    if len(y_) == 0 or y_.sum() == 0:
        return float("nan")
    order = np.argsort(-p_, kind="stable")
    precision = np.cumsum(y_[order]) / np.arange(1, len(y_) + 1)
    ok = np.flatnonzero(precision >= target)
    return float(p_[order][int(np.max(ok))]) if len(ok) else float("nan")


def lift_at_top(y: object, p: object, fraction: float = 0.1) -> float:
    y_, p_ = _as_arrays(y, p)
    if len(y_) == 0 or y_.mean() == 0:
        return float("nan")
    k = max(1, int(round(len(y_) * fraction)))
    top = np.argsort(-p_, kind="stable")[:k]
    return float(y_[top].mean() / y_.mean())


def grouped_bootstrap_ci(
    y: object, p: object, groups: object, metric: Metric, n_boot: int = 200, seed: int = 42, alpha: float = 0.05
) -> tuple[float, float]:
    """Percentile interval of `metric` when whole groups (requests) are resampled with replacement."""
    y_, p_ = _as_arrays(y, p)
    codes, _ = pd.factorize(pd.Series(np.asarray(groups)))
    if len(y_) == 0:
        return float("nan"), float("nan")
    rows_by_group = [np.flatnonzero(codes == g) for g in range(codes.max() + 1)]
    rng = np.random.default_rng(seed)
    values = []
    for _ in range(n_boot):
        pick = rng.integers(0, len(rows_by_group), len(rows_by_group))
        idx = np.concatenate([rows_by_group[i] for i in pick])
        values.append(metric(y_[idx], p_[idx]))
    arr = np.array(values, dtype=float)
    if np.isnan(arr).all():
        return float("nan"), float("nan")
    return float(np.nanpercentile(arr, 100 * alpha / 2)), float(np.nanpercentile(arr, 100 * (1 - alpha / 2)))


def paired_bootstrap_delta(
    y: object, p_new: object, p_base: object, groups: object, metric: Metric, n_boot: int = 200, seed: int = 42,
    alpha: float = 0.05,
) -> tuple[float, float, float]:
    """(delta, low, high) of metric(new) - metric(base), resampling whole groups so both models see the same rows."""
    y_, new_ = _as_arrays(y, p_new)
    _, base_ = _as_arrays(y, p_base)
    if len(y_) == 0:
        return float("nan"), float("nan"), float("nan")
    codes, _ = pd.factorize(pd.Series(np.asarray(groups)))
    rows_by_group = [np.flatnonzero(codes == g) for g in range(codes.max() + 1)]
    rng = np.random.default_rng(seed)
    deltas = []
    for _ in range(n_boot):
        pick = rng.integers(0, len(rows_by_group), len(rows_by_group))
        idx = np.concatenate([rows_by_group[i] for i in pick])
        deltas.append(metric(y_[idx], new_[idx]) - metric(y_[idx], base_[idx]))
    arr = np.array(deltas, dtype=float)
    point = metric(y_, new_) - metric(y_, base_)
    if np.isnan(arr).all():
        return float(point), float("nan"), float("nan")
    return float(point), float(np.nanpercentile(arr, 100 * alpha / 2)), float(np.nanpercentile(arr, 100 * (1 - alpha / 2)))


def evaluate_binary(y: object, p: object) -> dict[str, float]:
    return {
        "n": int(len(np.asarray(y))),
        "positive_rate": float(np.mean(np.asarray(y, dtype=float))) if len(np.asarray(y)) else float("nan"),
        "pr_auc": pr_auc(y, p),
        "roc_auc": roc_auc(y, p),
        "logloss": logloss(y, p),
        "brier": brier(y, p),
        "ece": expected_calibration_error(y, p),
        "recall_at_p50": recall_at_precision(y, p, 0.5),
        "recall_at_p70": recall_at_precision(y, p, 0.7),
        "recall_at_p90": recall_at_precision(y, p, 0.9),
        "lift_top_decile": lift_at_top(y, p, 0.1),
    }
