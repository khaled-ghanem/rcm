"""Fixed categorical vocabularies: rare and unseen categories become OTHER, missing stays missing."""

from __future__ import annotations

import pandas as pd

from rcm.data.membership import is_in

OTHER = "OTHER"


class CategoryVocabulary:
    def __init__(self, min_count: int = 50) -> None:
        self.min_count = min_count
        self.categories: dict[str, list[str]] = {}
        self.cardinality_before: dict[str, int] = {}

    def fit(self, frame: pd.DataFrame, columns: list[str]) -> CategoryVocabulary:
        for col in columns:
            counts = frame[col].dropna().astype(str).value_counts()
            self.cardinality_before[col] = int(len(counts))
            kept = sorted(c for c, n in counts.items() if n >= self.min_count and c != OTHER)
            self.categories[col] = kept + [OTHER]
        return self

    def transform_column(self, column: str, values: pd.Series) -> pd.Series:
        known = self.categories[column]
        sets = self.__dict__.setdefault("_sets", {})
        if column not in sets:
            sets[column] = frozenset(known)
        as_text = values.astype("string")
        mapped = as_text.where(is_in(as_text, sets[column]) | as_text.isna(), OTHER)
        return pd.Series(pd.Categorical(mapped.astype(object), categories=known), index=values.index)

    def get_state(self) -> dict:
        return {"min_count": self.min_count, "categories": self.categories, "before": self.cardinality_before}

    @classmethod
    def from_state(cls, state: dict) -> CategoryVocabulary:
        vocab = cls(min_count=state["min_count"])
        vocab.categories = {k: list(v) for k, v in state["categories"].items()}
        vocab.cardinality_before = dict(state["before"])
        return vocab
