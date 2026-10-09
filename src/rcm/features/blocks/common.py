"""Helpers shared by feature blocks."""

from __future__ import annotations

import numpy as np
import pandas as pd


def request_groups(df: pd.DataFrame) -> pd.Series:
    """request_key with every missing key replaced by a unique per-row key (a line alone is a request)."""
    key = df["request_key"].astype(object)
    unique = pd.Series("__row_" + pd.Series(np.arange(len(df))).astype(str).to_numpy(), index=df.index)
    return key.where(key.notna(), unique)


def line_order(df: pd.DataFrame, groups: pd.Series) -> pd.Series:
    """1-based position of each line inside its request, ordered by service time then input order."""
    frame = pd.DataFrame(
        {"g": groups.to_numpy(), "t": df["service_dt"].to_numpy(), "i": np.arange(len(df))}, index=df.index
    )
    ordered = frame.sort_values(["g", "t", "i"], kind="stable", na_position="last")
    position = ordered.groupby("g", sort=False).cumcount() + 1
    return position.reindex(df.index)


def safe_divide(numerator: pd.Series, denominator: pd.Series) -> pd.Series:
    """Division that yields NaN, never inf, for zero or negative denominators."""
    den = denominator.where(denominator > 0)
    return (numerator / den).replace([np.inf, -np.inf], np.nan)
