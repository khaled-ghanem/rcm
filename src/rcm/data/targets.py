"""Target construction from the cleaned frame. One place defines what 'cut' and 'rejected' mean."""

from __future__ import annotations

import numpy as np
import pandas as pd

from rcm.data.schema import (
    OUTCOME_PARTIAL,
    OUTCOME_REJECTED,
    OUTCOME_TO_LABEL,
    SchemaError,
    require_columns,
)


def build_targets(df: pd.DataFrame) -> pd.DataFrame:
    """Return y3 (0 approved, 1 partial, 2 rejected), y_cut and y_rej for rows with a known outcome.

    Rows whose outcome is not one of the three known values raise: callers must filter with
    `train_eligible` first, so an unknown outcome is never silently turned into 'approved'.
    """
    require_columns(df, ("outcome",), "build_targets")
    unknown = ~df["outcome"].isin(OUTCOME_TO_LABEL)
    if unknown.any():
        raise SchemaError(f"build_targets: {int(unknown.sum())} rows have an unknown outcome")
    y3 = df["outcome"].map(OUTCOME_TO_LABEL).astype(np.int8)
    return pd.DataFrame(
        {
            "y3": y3,
            "y_cut": df["outcome"].isin([OUTCOME_PARTIAL, OUTCOME_REJECTED]).astype(np.int8),
            "y_rej": (df["outcome"] == OUTCOME_REJECTED).astype(np.int8),
        },
        index=df.index,
    )
