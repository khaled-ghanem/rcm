"""Final training: seed-bagged LightGBM heads for 'cut' (partial or rejected) and 'reject'."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import lightgbm as lgb
import pandas as pd

from rcm.data.dataset import Partitions
from rcm.data.schema import assert_no_leakage
from rcm.features.pipeline import FeaturePipeline
from rcm.models.lgbm import HEAD_OBJECTIVES, mean_predict, train_head

DEFAULT_SEEDS = (42, 43, 44, 45, 46)
HEAD_TARGETS = {"cut": "y_cut", "reject": "y_rej"}


@dataclass
class TrainedModel:
    name: str
    pipeline: FeaturePipeline
    boosters: dict[str, list[lgb.Booster]]
    params: dict[str, Any]
    seeds: tuple[int, ...]
    train_rows: dict[str, int] = field(default_factory=dict)

    def predict_raw(self, features: pd.DataFrame) -> dict[str, Any]:
        return {head: mean_predict(boosters, features) for head, boosters in self.boosters.items()}

    @property
    def feature_names(self) -> list[str]:
        return self.pipeline.columns

    @property
    def best_rounds(self) -> dict[str, list[int]]:
        return {h: [b.best_iteration for b in bs] for h, bs in self.boosters.items()}


def train_model(
    name: str,
    partitions: Partitions,
    groups: tuple[str, ...],
    params: dict[str, Any] | None = None,
    seeds: tuple[int, ...] = DEFAULT_SEEDS,
) -> tuple[TrainedModel, pd.DataFrame, pd.DataFrame]:
    """Fit the feature pipeline on `fit`, train all heads with early stopping on `calib`.

    Returns the model plus the feature matrices for `fit` (out-of-fold) and `calib`.
    """
    params = params or {}
    fit, calib = partitions.fit, partitions.calib
    pipeline = FeaturePipeline(groups)
    x_fit = pipeline.fit_transform(fit, fit["y_cut"])
    x_calib = pipeline.transform(calib)
    assert_no_leakage(list(x_fit.columns))
    boosters: dict[str, list[lgb.Booster]] = {head: [] for head in HEAD_OBJECTIVES}
    for head, target in HEAD_TARGETS.items():
        for seed in seeds:
            boosters[head].append(train_head(x_fit, fit[target], x_calib, calib[target], params, seed))
    model = TrainedModel(
        name=name, pipeline=pipeline, boosters=boosters, params=params, seeds=tuple(seeds),
        train_rows={"fit": len(fit), "calib": len(calib)},
    )
    return model, x_fit, x_calib
