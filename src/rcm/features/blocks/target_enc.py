from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd

from rcm.features.blocks.base import FeatureBlock, register_block
from rcm.features.spec import GROUP_TARGET_ENC

SMOOTHING = 50.0
COUNT_CAP = 10_000


def _keys_service(df: pd.DataFrame) -> pd.Series:
    return df["service_key"].astype(object)


def _keys_payer_service(df: pd.DataFrame) -> pd.Series:
    return (df["payer"].astype(str) + "|" + df["service_key"].astype(str)).astype(object)


def _keys_icd_service(df: pd.DataFrame) -> pd.Series:
    icd = df["icd_category"]
    return (icd.astype(str) + "|" + df["service_key"].astype(str)).where(icd.notna()).astype(object)


def _keys_payer(df: pd.DataFrame) -> pd.Series:
    return df["payer"].astype(object)


# feature stem -> (key builder, count feature name or None)
ENCODINGS: dict[str, tuple[Callable[[pd.DataFrame], pd.Series], str | None]] = {
    "te_service": (_keys_service, "n_service"),
    "te_payer_service": (_keys_payer_service, "n_payer_service"),
    "te_icd_service": (_keys_icd_service, "n_icd_service"),
    "te_payer": (_keys_payer, None),
}


def smoothed_rate(sum_y: pd.Series, count: pd.Series, prior: float, m: float = SMOOTHING) -> pd.Series:
    return (sum_y + m * prior) / (count + m)


class _Table:
    """sum of labels and row count per key."""

    def __init__(self) -> None:
        self.sum_y: dict[Any, float] = {}
        self.count: dict[Any, float] = {}

    def fit(self, keys: pd.Series, y: pd.Series) -> _Table:
        frame = pd.DataFrame({"k": keys, "y": y.to_numpy()}).dropna(subset=["k"])
        agg = frame.groupby("k")["y"].agg(["sum", "count"])
        self.sum_y, self.count = agg["sum"].to_dict(), agg["count"].to_dict()
        return self

    def encode(self, keys: pd.Series, prior: float) -> tuple[pd.Series, pd.Series]:
        n = keys.map(self.count).fillna(0.0).astype(float)
        s = keys.map(self.sum_y).fillna(0.0).astype(float)
        return smoothed_rate(s, n, prior), n


@register_block
class TargetEncodingBlock(FeatureBlock):
    """Smoothed historical cut rate per key. Training rows get out-of-fold values to avoid self-leakage."""

    group = GROUP_TARGET_ENC

    def __init__(self) -> None:
        self.prior = 0.0
        self.tables: dict[str, _Table] = {}

    def fit(self, df: pd.DataFrame, y: pd.Series) -> TargetEncodingBlock:
        self.prior = float(y.mean()) if len(y) else 0.0
        self.tables = {stem: _Table().fit(build(df), y) for stem, (build, _) in ENCODINGS.items()}
        return self

    def _encode(self, df: pd.DataFrame, tables: dict[str, _Table], prior: float) -> pd.DataFrame:
        out = pd.DataFrame(index=df.index)
        for stem, (build, count_name) in ENCODINGS.items():
            rate, n = tables[stem].encode(build(df), prior)
            out[stem] = rate
            if count_name:
                out[count_name] = n.clip(upper=COUNT_CAP)
        return out[self.names]

    def transform(self, df: pd.DataFrame) -> pd.DataFrame:
        return self._encode(df, self.tables, self.prior)

    def transform_oof(self, df: pd.DataFrame, y: pd.Series, folds: np.ndarray) -> pd.DataFrame:
        parts = []
        for fold in np.unique(folds):
            held = folds == fold
            train = ~held
            prior = float(y[train].mean()) if train.any() else self.prior
            tables = {stem: _Table().fit(build(df[train]), y[train]) for stem, (build, _) in ENCODINGS.items()}
            parts.append(self._encode(df[held], tables, prior))
        return pd.concat(parts).reindex(df.index)

    def get_state(self) -> dict[str, Any]:
        return {
            "prior": self.prior,
            "tables": {k: {"sum_y": t.sum_y, "count": t.count} for k, t in self.tables.items()},
        }

    def set_state(self, state: dict[str, Any]) -> None:
        self.prior = float(state["prior"])
        self.tables = {}
        for stem, payload in state["tables"].items():
            table = _Table()
            table.sum_y, table.count = dict(payload["sum_y"]), dict(payload["count"])
            self.tables[stem] = table
