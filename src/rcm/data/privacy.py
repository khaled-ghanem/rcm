"""Small-cell suppression and keyed hashing for identifiers."""

from __future__ import annotations

import hashlib
import hmac

import pandas as pd

MIN_CELL = 20


def hash_identifier(value: str, secret: str) -> str:
    """HMAC-SHA256 of an identifier. The same value and secret always give the same digest."""
    return hmac.new(secret.encode("utf-8"), value.encode("utf-8"), hashlib.sha256).hexdigest()


def suppress_small_cells(table: pd.DataFrame, count_column: str, min_cell: int = MIN_CELL) -> pd.DataFrame:
    """Drop rows of an aggregated table whose count is below `min_cell`."""
    if count_column not in table.columns:
        raise KeyError(count_column)
    return table.loc[table[count_column] >= min_cell].reset_index(drop=True)
