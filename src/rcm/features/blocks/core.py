from __future__ import annotations

import pandas as pd

from rcm.features.blocks.base import FeatureBlock, register_block
from rcm.features.blocks.common import safe_divide
from rcm.features.spec import GROUP_CORE, names_of_kind


@register_block
class CoreBlock(FeatureBlock):
    group = GROUP_CORE

    def transform(self, df: pd.DataFrame) -> pd.DataFrame:
        out = pd.DataFrame(index=df.index)
        for name in names_of_kind("cat", [GROUP_CORE]):
            out[name] = df[name]
        for name in ("request_qty", "request_amount", "copay_pct", "cap_sar", "visit_to_request_hours"):
            out[name] = pd.to_numeric(df[name], errors="coerce")
        out["unit_price"] = safe_divide(out["request_amount"], out["request_qty"])
        out["request_hour"] = df["service_dt"].dt.hour
        out["request_weekday"] = df["service_dt"].dt.weekday
        out["is_pharmacy"] = df["is_pharmacy"].fillna(False).astype(bool)
        out["is_staff_policy"] = df["is_staff_policy"].fillna(False).astype(bool)
        out["copay_known"] = out["copay_pct"].notna()
        out["cap_known"] = out["cap_sar"].notna()
        return out[self.names]
