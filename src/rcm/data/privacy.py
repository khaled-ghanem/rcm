"""Small-cell suppression for aggregated tables (keyed hashing of identifiers is rcm.platform.hashing)."""

from __future__ import annotations

import pandas as pd

MIN_CELL = 20


def suppress_small_cells(table: pd.DataFrame, count_column: str, min_cell: int = MIN_CELL) -> pd.DataFrame:
    """Drop rows of an aggregated table whose count is below `min_cell`."""
    if count_column not in table.columns:
        raise KeyError(count_column)
    return table.loc[table[count_column] >= min_cell].reset_index(drop=True)
