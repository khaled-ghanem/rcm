from __future__ import annotations

from typing import Any

import pandas as pd

from rcm.features.blocks.base import FeatureBlock, register_block
from rcm.features.blocks.common import safe_divide
from rcm.features.spec import GROUP_PRICE

MIN_PAIR_ROWS = 20


def _unit_price(df: pd.DataFrame) -> pd.Series:
    return safe_divide(
        pd.to_numeric(df["request_amount"], errors="coerce"), pd.to_numeric(df["request_qty"], errors="coerce")
    )


def _pair_key(df: pd.DataFrame) -> pd.Series:
    return df["payer"].astype(str) + "|" + df["service_key"].astype(str)


@register_block
class PriceBlock(FeatureBlock):
    """Price relative to the usual training price of the same service (and payer). Label-free, so no OOF."""

    group = GROUP_PRICE

    def __init__(self) -> None:
        self.service_median: dict[str, float] = {}
        self.pair_median: dict[str, float] = {}

    def fit(self, df: pd.DataFrame, y: pd.Series) -> PriceBlock:
        frame = pd.DataFrame({"u": _unit_price(df), "s": df["service_key"].astype(str), "p": _pair_key(df)})
        frame = frame.dropna(subset=["u"])
        self.service_median = frame.groupby("s")["u"].median().to_dict()
        pairs = frame.groupby("p")["u"]
        medians, sizes = pairs.median(), pairs.size()
        self.pair_median = medians[sizes >= MIN_PAIR_ROWS].to_dict()
        return self

    @staticmethod
    def _ratio(unit: pd.Series, median: pd.Series) -> pd.Series:
        ratio = safe_divide(unit, median)
        return ratio.where(median.notna() & (median > 0), 1.0).where(unit.notna())

    def transform(self, df: pd.DataFrame) -> pd.DataFrame:
        unit = _unit_price(df)
        service_median = df["service_key"].astype(str).map(self.service_median)
        pair_median = _pair_key(df).map(self.pair_median)
        by_service = self._ratio(unit, service_median)
        by_pair = self._ratio(unit, pair_median).where(pair_median.notna(), by_service)
        return pd.DataFrame(
            {"price_ratio_service": by_service, "price_ratio_payer_service": by_pair}, index=df.index
        )[self.names]

    def get_state(self) -> dict[str, Any]:
        return {"service_median": self.service_median, "pair_median": self.pair_median}

    def set_state(self, state: dict[str, Any]) -> None:
        self.service_median = dict(state["service_median"])
        self.pair_median = dict(state["pair_median"])
