"""Row chunks that never split a request, so request-level features are identical in batch and alone."""

from __future__ import annotations

from collections.abc import Iterator

import numpy as np
import pandas as pd

from rcm.features.blocks.common import request_groups

DEFAULT_CHUNK_ROWS = 50_000


def iter_request_chunks(df: pd.DataFrame, max_rows: int = DEFAULT_CHUNK_ROWS) -> Iterator[pd.DataFrame]:
    if max_rows < 1:
        raise ValueError("max_rows must be >= 1")
    if len(df) == 0:
        return
    codes, _ = pd.factorize(request_groups(df))
    sizes = np.bincount(codes)
    chunk_of_request = (np.cumsum(sizes) - sizes) // max_rows
    chunk_of_row = chunk_of_request[codes]
    for chunk_id in np.unique(chunk_of_row):
        yield df.loc[chunk_of_row == chunk_id]
