"""Is each value in a set of known values, fast for the one-request case and the large-upload case alike.

`Series.isin(list)` builds a hash table of the whole list on every call: nothing for a 500k-line upload, but most of
the time of a one-line API request when the list holds thousands of known names. Small frames use Python set
membership on a set built once; large frames keep the vectorised path.
"""

from __future__ import annotations

from collections.abc import Collection

import pandas as pd

VECTORISED_FROM = 20_000  # rows


def is_in(values: pd.Series, known: Collection[str]) -> pd.Series:
    """`values.astype("string").isin(known)` (missing values are never known)."""
    text = values.astype("string")
    if len(text) >= VECTORISED_FROM:
        return text.isin(known)
    members = known if isinstance(known, set | frozenset) else frozenset(known)
    return pd.Series([v in members if isinstance(v, str) else False for v in text.astype(object)], index=values.index,
                     dtype=bool)
