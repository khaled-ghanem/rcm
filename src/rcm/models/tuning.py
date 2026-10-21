"""Hyper-parameter search (Optuna) for the LightGBM heads.

Honest by construction: the search never sees the `valid` months. The `fit` partition is split by time
into an earlier part (trained on) and its last months (`tune_valid`, scored); `calib` only does early
stopping, exactly as in final training. Only the cut head is tuned; the same parameters are used for the
reject head. Tuned values are returned as a plain dict that `ml/train_final.py --params` accepts.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import optuna
import pandas as pd

from rcm.data.dataset import Partitions
from rcm.data.schema import SchemaError
from rcm.features.pipeline import FeaturePipeline
from rcm.features.spec import DEFAULT_GROUPS
from rcm.models import metrics as M
from rcm.models.lgbm import mean_predict, train_head

TUNE_MONTHS = 2
MIN_IMPROVEMENT = 0.002  # PR-AUC; below this the tuned parameters are not worth switching to


@dataclass
class TuneResult:
    best_params: dict[str, Any]
    best_value: float
    baseline_value: float
    n_trials: int

    @property
    def improvement(self) -> float:
        return self.best_value - self.baseline_value

    @property
    def worth_using(self) -> bool:
        return self.improvement >= MIN_IMPROVEMENT


def tuning_split(fit: pd.DataFrame, tune_months: int = TUNE_MONTHS) -> tuple[pd.DataFrame, pd.DataFrame]:
    months = sorted(fit["event_month"].dropna().unique())
    if len(months) <= tune_months:
        raise SchemaError(f"tuning_split: need more than {tune_months} months in fit, found {len(months)}")
    held = set(months[-tune_months:])
    is_held = fit["event_month"].isin(held)
    return fit.loc[~is_held], fit.loc[is_held]


def suggest_params(trial: optuna.Trial) -> dict[str, Any]:
    return {
        "learning_rate": trial.suggest_float("learning_rate", 0.02, 0.15, log=True),
        "num_leaves": trial.suggest_int("num_leaves", 15, 255, log=True),
        "min_data_in_leaf": trial.suggest_int("min_data_in_leaf", 20, 400, log=True),
        "feature_fraction": trial.suggest_float("feature_fraction", 0.5, 1.0),
        "bagging_fraction": trial.suggest_float("bagging_fraction", 0.5, 1.0),
        "lambda_l2": trial.suggest_float("lambda_l2", 1e-2, 50.0, log=True),
        "lambda_l1": trial.suggest_float("lambda_l1", 1e-3, 10.0, log=True),
        "cat_smooth": trial.suggest_float("cat_smooth", 5.0, 100.0, log=True),
    }


def tune(
    partitions: Partitions,
    n_trials: int = 30,
    timeout_seconds: float | None = None,
    seed: int = 42,
    base_params: dict[str, Any] | None = None,
) -> TuneResult:
    base_params = base_params or {}
    tune_fit, tune_valid = tuning_split(partitions.fit)
    calib = partitions.calib
    pipeline = FeaturePipeline(DEFAULT_GROUPS)
    x_fit = pipeline.fit_transform(tune_fit, tune_fit["y_cut"])
    x_stop, x_val = pipeline.transform(calib), pipeline.transform(tune_valid)
    y_val = tune_valid["y_cut"].to_numpy()

    def score(params: dict[str, Any]) -> float:
        booster = train_head(x_fit, tune_fit["y_cut"], x_stop, calib["y_cut"], {**base_params, **params}, seed)
        return float(M.pr_auc(y_val, mean_predict([booster], x_val)))

    optuna.logging.set_verbosity(optuna.logging.WARNING)
    study = optuna.create_study(direction="maximize", sampler=optuna.samplers.TPESampler(seed=seed))
    baseline = score({})
    study.optimize(lambda trial: score(suggest_params(trial)), n_trials=n_trials, timeout=timeout_seconds)
    if len(study.trials) == 0 or study.best_value <= baseline:
        return TuneResult({}, baseline, baseline, len(study.trials))
    return TuneResult(dict(study.best_params), float(study.best_value), baseline, len(study.trials))
