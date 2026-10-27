from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd

from rcm.features.blocks.base import FeatureBlock, register_block
from rcm.features.blocks.clinical import split_categories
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
        # plain dict lookups: Series.map(dict) turns the whole table into an index on every call, which made scoring
        # one line take about half a second; a missing or NaN key counts 0, as before
        n = pd.Series([self.count.get(k, 0.0) for k in keys], index=keys.index, dtype=float)
        s = pd.Series([self.sum_y.get(k, 0.0) for k in keys], index=keys.index, dtype=float)
        return smoothed_rate(s, n, prior), n


class _SingleKeyEncoding:
    """One smoothed cut rate (and optionally a count) per value of a single key."""

    def __init__(self, stem: str, build: Callable[[pd.DataFrame], pd.Series], count_name: str | None) -> None:
        self.stem, self.build, self.count_name = stem, build, count_name

    def fit(self, df: pd.DataFrame, y: pd.Series) -> _Table:
        return _Table().fit(self.build(df), y)

    def apply(self, table: _Table, df: pd.DataFrame, prior: float) -> pd.DataFrame:
        rate, n = table.encode(self.build(df), prior)
        out = pd.DataFrame({self.stem: rate}, index=df.index)
        if self.count_name:
            out[self.count_name] = n.clip(upper=COUNT_CAP)
        return out


class _IcdAnyEncoding:
    """Cut rate of (diagnosis category, service) over EVERY documented diagnosis of the line.

    An insurer can accept a service because of a secondary diagnosis. For each line the pairs
    (category_i | service) are looked up and summarised: `te_icd_any_min` is the rate of the most
    favourable diagnosis (the one most likely to justify the service), `te_icd_any_mean` the average.
    A line is counted once per category it carries. Lines with no diagnosis get NaN.
    """

    names = ("te_icd_any_min", "te_icd_any_mean")

    @staticmethod
    def _pairs(df: pd.DataFrame) -> pd.DataFrame:
        frame = pd.DataFrame({
            "pos": np.arange(len(df)), "cat": split_categories(df["icd_categories"]).to_numpy(),
            "svc": df["service_key"].astype(str).to_numpy(),
        }).explode("cat").dropna(subset=["cat"])
        # a comprehension, not Series addition: it also works on an empty frame whatever the string backend
        frame["key"] = pd.Series([f"{c}|{s}" for c, s in zip(frame["cat"], frame["svc"], strict=True)], index=frame.index, dtype=object)
        return frame.drop_duplicates(subset=["pos", "key"])  # a repeated category counts once per line

    def fit(self, df: pd.DataFrame, y: pd.Series) -> _Table:
        pairs = self._pairs(df)
        return _Table().fit(pairs["key"], pd.Series(y.to_numpy()[pairs["pos"].to_numpy()]))

    def apply(self, table: _Table, df: pd.DataFrame, prior: float) -> pd.DataFrame:
        pairs = self._pairs(df)
        rate, _ = table.encode(pairs["key"], prior)
        summary = rate.groupby(pairs["pos"].to_numpy()).agg(["min", "mean"]).reindex(np.arange(len(df)))
        return pd.DataFrame(
            {"te_icd_any_min": summary["min"].to_numpy(), "te_icd_any_mean": summary["mean"].to_numpy()}, index=df.index
        )


ENCODINGS: dict[str, _SingleKeyEncoding | _IcdAnyEncoding] = {
    "te_service": _SingleKeyEncoding("te_service", _keys_service, "n_service"),
    "te_payer_service": _SingleKeyEncoding("te_payer_service", _keys_payer_service, "n_payer_service"),
    "te_icd_service": _SingleKeyEncoding("te_icd_service", _keys_icd_service, "n_icd_service"),
    "te_payer": _SingleKeyEncoding("te_payer", _keys_payer, None),
    "te_icd_any": _IcdAnyEncoding(),
}


@register_block
class TargetEncodingBlock(FeatureBlock):
    """Smoothed historical cut rate per key. Training rows get out-of-fold values to avoid self-leakage."""

    group = GROUP_TARGET_ENC

    def __init__(self) -> None:
        self.prior = 0.0
        self.tables: dict[str, _Table] = {}

    def fit(self, df: pd.DataFrame, y: pd.Series) -> TargetEncodingBlock:
        self.prior = float(y.mean()) if len(y) else 0.0
        self.tables = {name: encoding.fit(df, y) for name, encoding in ENCODINGS.items()}
        return self

    def _encode(self, df: pd.DataFrame, tables: dict[str, _Table], prior: float) -> pd.DataFrame:
        parts = [encoding.apply(tables[name], df, prior) for name, encoding in ENCODINGS.items()]
        return pd.concat(parts, axis=1)[self.names]

    def transform(self, df: pd.DataFrame) -> pd.DataFrame:
        return self._encode(df, self.tables, self.prior)

    def transform_oof(self, df: pd.DataFrame, y: pd.Series, folds: np.ndarray) -> pd.DataFrame:
        parts = []
        for fold in np.unique(folds):
            held = folds == fold
            train = ~held
            prior = float(y[train].mean()) if train.any() else self.prior
            tables = {name: encoding.fit(df[train], y[train]) for name, encoding in ENCODINGS.items()}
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
