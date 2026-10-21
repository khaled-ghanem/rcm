"""Thin LightGBM wrapper: one place defines default parameters and how a head is trained."""

from __future__ import annotations

from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd

DEFAULT_PARAMS: dict[str, Any] = {
    "learning_rate": 0.05,
    "num_leaves": 63,
    "min_data_in_leaf": 100,
    "feature_fraction": 0.8,
    "bagging_fraction": 0.8,
    "bagging_freq": 1,
    "lambda_l2": 5.0,
    "lambda_l1": 0.0,
    "max_depth": -1,
    "cat_smooth": 20.0,
    "min_data_per_group": 100,
    "max_rounds": 2000,
    "early_stopping_rounds": 100,
}
_NON_LGB_KEYS = {"max_rounds", "early_stopping_rounds"}

HEAD_OBJECTIVES = {"cut": "binary", "reject": "binary"}


def train_booster(
    x_fit: pd.DataFrame,
    y_fit: pd.Series,
    x_stop: pd.DataFrame,
    y_stop: pd.Series,
    params: dict[str, Any],
    seed: int,
    objective: dict[str, Any],
    weight: np.ndarray | None = None,
) -> lgb.Booster:
    """Train one booster with early stopping. `objective` holds the objective/metric (and num_class).

    `weight` is an optional per-row weight for the fit rows (the stop set is never weighted).
    """
    merged = {**DEFAULT_PARAMS, **params}
    lgb_params = {k: v for k, v in merged.items() if k not in _NON_LGB_KEYS}
    lgb_params.update(
        **objective, seed=seed, verbosity=-1, deterministic=True, force_row_wise=True, num_threads=0,
    )
    train_set = lgb.Dataset(x_fit, label=y_fit.to_numpy(), weight=weight)
    stop_set = lgb.Dataset(x_stop, label=y_stop.to_numpy(), reference=train_set)
    return lgb.train(
        lgb_params, train_set, num_boost_round=int(merged["max_rounds"]), valid_sets=[stop_set],
        callbacks=[lgb.early_stopping(int(merged["early_stopping_rounds"]), verbose=False)],
    )


BINARY_OBJECTIVE = {"objective": "binary", "metric": "binary_logloss"}


def train_head(
    x_fit: pd.DataFrame,
    y_fit: pd.Series,
    x_stop: pd.DataFrame,
    y_stop: pd.Series,
    params: dict[str, Any],
    seed: int,
) -> lgb.Booster:
    return train_booster(x_fit, y_fit, x_stop, y_stop, params, seed, BINARY_OBJECTIVE)


def mean_predict(boosters: list[lgb.Booster], x: pd.DataFrame) -> np.ndarray:
    if not boosters:
        raise ValueError("No boosters to predict with")
    if len(x) == 0:
        return np.zeros(0)
    return np.mean([b.predict(x, num_iteration=b.best_iteration) for b in boosters], axis=0)
