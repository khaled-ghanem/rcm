from __future__ import annotations

import pandas as pd

from rcm.features.blocks.base import FeatureBlock, register_block
from rcm.features.blocks.common import line_order, request_groups, safe_divide
from rcm.features.spec import GROUP_REQUEST


@register_block
class RequestBlock(FeatureBlock):
    """Features computed across the lines of one request. Outcomes are never read."""

    group = GROUP_REQUEST

    def transform(self, df: pd.DataFrame) -> pd.DataFrame:
        groups = request_groups(df)
        amount = pd.to_numeric(df["request_amount"], errors="coerce")
        by_request = amount.groupby(groups)
        out = pd.DataFrame(index=df.index)
        out["n_lines_in_request"] = groups.groupby(groups).transform("size")
        out["n_distinct_services_in_request"] = df["service_key"].fillna("").groupby(groups).transform("nunique")
        out["request_total_amount"] = by_request.transform("sum")
        out["share_of_request_amount"] = safe_divide(amount, out["request_total_amount"])
        position = line_order(df, groups)
        out["line_position"] = position
        pair = pd.MultiIndex.from_arrays([groups.to_numpy(), df["service_key"].fillna("").to_numpy()])
        pair_size = pd.Series(1, index=df.index).groupby(pair).transform("size")
        pair_rank = position.groupby(pair).rank(method="first")
        duplicated = pair_size > 1
        out["dup_position"] = pair_rank.where(duplicated, 0)
        out["dup_service_in_request"] = duplicated
        return out[self.names]
