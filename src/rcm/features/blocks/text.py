from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from scipy.sparse import hstack
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer

from rcm.features.blocks.base import FeatureBlock, register_block
from rcm.features.spec import GROUP_TEXT, TEXT_COMPONENTS

MIN_DOCS = 200  # fewer reliable complaints than this: the block stays empty (NaN) rather than learn noise
MAX_FIT_DOCS = 200_000


@register_block
class TextBlock(FeatureBlock):
    """TF-IDF (words + character n-grams, so Arabic and English spellings both work) reduced by SVD.

    Fitted on complaints of reliable months only and without labels, so there is no leakage and no
    out-of-fold step. Not in the default groups: enable it only if an experiment shows it helps
    (ml/experiment_text.py). Lines without a usable complaint get NaN.
    """

    group = GROUP_TEXT

    def __init__(self) -> None:
        self.word: TfidfVectorizer | None = None
        self.char: TfidfVectorizer | None = None
        self.svd: TruncatedSVD | None = None

    @staticmethod
    def _documents(df: pd.DataFrame) -> pd.Series:
        reliable = ~df["clinical_defect"].fillna(False).astype(bool)
        text = df["chief_complains"].fillna("").astype(str).str.strip().str.lower()
        return text.where(reliable, "")

    def fit(self, df: pd.DataFrame, y: pd.Series) -> TextBlock:
        docs = self._documents(df)
        docs = docs[docs.ne("")]
        if len(docs) < MIN_DOCS:
            return self
        docs = docs.sample(MAX_FIT_DOCS, random_state=0) if len(docs) > MAX_FIT_DOCS else docs
        self.word = TfidfVectorizer(analyzer="word", ngram_range=(1, 2), min_df=5, max_features=20_000, sublinear_tf=True)
        self.char = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=5, max_features=30_000, sublinear_tf=True)
        matrix = hstack([self.word.fit_transform(docs), self.char.fit_transform(docs)]).tocsr()
        components = max(1, min(TEXT_COMPONENTS, matrix.shape[1] - 1, matrix.shape[0] - 1))
        self.svd = TruncatedSVD(n_components=components, random_state=0).fit(matrix)
        return self

    def transform(self, df: pd.DataFrame) -> pd.DataFrame:
        out = pd.DataFrame(np.nan, index=df.index, columns=self.names)
        if self.svd is None or self.word is None or self.char is None:
            return out
        docs = self._documents(df)
        present = docs.ne("").to_numpy()
        if not present.any():
            return out
        subset = docs[present]
        reduced = self.svd.transform(hstack([self.word.transform(subset), self.char.transform(subset)]).tocsr())
        values = np.full((len(df), len(self.names)), np.nan)
        values[np.flatnonzero(present)[:, None], np.arange(reduced.shape[1])] = reduced
        return pd.DataFrame(values, index=df.index, columns=self.names)

    def get_state(self) -> dict[str, Any]:
        return {"word": self.word, "char": self.char, "svd": self.svd}

    def set_state(self, state: dict[str, Any]) -> None:
        self.word, self.char, self.svd = state["word"], state["char"], state["svd"]
