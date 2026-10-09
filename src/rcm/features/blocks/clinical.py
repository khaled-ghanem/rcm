from __future__ import annotations

import pandas as pd

from rcm.features.blocks.base import FeatureBlock, register_block
from rcm.features.spec import GROUP_CLINICAL


@register_block
class ClinicalBlock(FeatureBlock):
    """Diagnosis, complaint and age features. Every value is missing in defect months by construction."""

    group = GROUP_CLINICAL

    def transform(self, df: pd.DataFrame) -> pd.DataFrame:
        reliable = ~df["clinical_defect"].fillna(False).astype(bool)
        out = pd.DataFrame(index=df.index)
        category = df["icd_category"].where(reliable)
        out["icd_category"] = category
        out["icd_block"] = category.astype("string").str[:1].str.upper().astype(object)
        out["age"] = pd.to_numeric(df["age"], errors="coerce").where(reliable)
        out["n_icd"] = pd.to_numeric(df["n_icd"], errors="coerce").where(reliable)
        out["chief_len"] = pd.to_numeric(df["chief_len"], errors="coerce").where(reliable)
        for flag, source in (("icd_present", "has_icd"), ("text_present", "has_text"), ("age_present", "has_age")):
            out[flag] = df[source].fillna(False).astype(bool) & reliable
        return out[self.names]
