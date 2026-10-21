from __future__ import annotations

from typing import Any

import pandas as pd

from rcm.features.blocks.base import FeatureBlock, register_block
from rcm.features.spec import GROUP_CLINICAL, TOP_ICD_SLOTS

ICD_SEPARATOR = "|"


def split_categories(series: pd.Series) -> pd.Series:
    """'E11|I10' -> ['E11', 'I10']; a missing or empty cell -> []."""
    return series.fillna("").astype(str).map(lambda text: [c for c in text.split(ICD_SEPARATOR) if c])


@register_block
class ClinicalBlock(FeatureBlock):
    """Diagnosis, complaint and age features. Every value is missing in defect months by construction.

    Diagnoses: the primary category plus a multi-hot over the TOP_ICD_SLOTS most frequent categories
    among ALL documented codes. An insurer can accept a service because of a secondary diagnosis, so
    the primary code alone is not enough. Slot i holds the i-th most frequent training category (the
    mapping is fitted and saved with the pipeline); `icd_top_NN` is 1 when that category is present.
    """

    group = GROUP_CLINICAL

    def __init__(self) -> None:
        self.top_categories: list[str] = []

    def fit(self, df: pd.DataFrame, y: pd.Series) -> ClinicalBlock:
        reliable = ~df["clinical_defect"].fillna(False).astype(bool)
        lists = split_categories(df["icd_categories"].where(reliable))
        counts = lists.explode().dropna().value_counts()
        # ties broken alphabetically so that the slot order is reproducible
        ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        self.top_categories = [category for category, _ in ranked[:TOP_ICD_SLOTS]]
        return self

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
        text = df["icd_categories"].where(reliable).fillna("").astype(str)
        for slot in range(1, TOP_ICD_SLOTS + 1):
            name = f"icd_top_{slot:02d}"
            if slot <= len(self.top_categories):
                out[name] = text.str.contains(rf"(?:^|\{ICD_SEPARATOR}){self.top_categories[slot - 1]}(?:\{ICD_SEPARATOR}|$)", regex=True)
            else:
                out[name] = False
        return out[self.names]

    def get_state(self) -> dict[str, Any]:
        return {"top_categories": self.top_categories}

    def set_state(self, state: dict[str, Any]) -> None:
        self.top_categories = list(state["top_categories"])
