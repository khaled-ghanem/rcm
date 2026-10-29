"""FeaturePipeline: composes registered FeatureBlocks, applies vocabularies, fixes dtypes and column order.

The same object is used for training and for serving, which is what guarantees feature parity.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.model_selection import GroupKFold

import rcm.features.blocks  # noqa: F401  (registers the built-in blocks)
from rcm.data.schema import SchemaError, assert_no_leakage
from rcm.features.blocks.base import FeatureBlock, block_for
from rcm.features.blocks.common import request_groups
from rcm.features.chunking import DEFAULT_CHUNK_ROWS, iter_request_chunks
from rcm.features.spec import ALL_GROUPS, DEFAULT_GROUPS, feature_names, get_features, names_of_kind
from rcm.features.vocabulary import CategoryVocabulary

STATE_FILE = "pipeline.joblib"
OOF_FOLDS = 5


class NotFittedError(RuntimeError):
    pass


class FeaturePipeline:
    def __init__(self, groups: Iterable[str] = DEFAULT_GROUPS, min_count: int = 50, n_folds: int = OOF_FOLDS) -> None:
        self.groups = tuple(groups)
        self.min_count = min_count
        self.n_folds = n_folds
        self.blocks: list[FeatureBlock] = [block_for(g) for g in self._ordered_groups()]
        self.vocabulary: CategoryVocabulary | None = None
        assert_no_leakage([src for spec in get_features(self.groups) for src in spec.sources])

    def _ordered_groups(self) -> list[str]:
        return sorted(self.groups, key=ALL_GROUPS.index)

    @property
    def columns(self) -> list[str]:
        return feature_names(self.groups)

    @property
    def signature(self) -> str:
        payload = json.dumps([(f.name, f.kind) for f in get_features(self.groups)])
        return hashlib.sha256(payload.encode()).hexdigest()[:12]

    def _raw(self, df: pd.DataFrame, parts: list[pd.DataFrame]) -> pd.DataFrame:
        return pd.concat(parts, axis=1)[self.columns] if parts else pd.DataFrame(index=df.index)

    def _require_sources(self, df: pd.DataFrame) -> None:
        needed = {src for spec in get_features(self.groups) for src in spec.sources}
        missing = sorted(needed - set(df.columns))
        if missing:
            raise SchemaError(f"FeaturePipeline: columns {missing} are missing; re-run the cleaner (make clean-data)")

    def fit(self, df: pd.DataFrame, y: pd.Series) -> FeaturePipeline:
        self._require_sources(df)
        for block in self.blocks:
            block.fit(df, y)
        raw = self._raw(df, [b.transform(df) for b in self.blocks])
        self.vocabulary = CategoryVocabulary(self.min_count).fit(raw, names_of_kind("cat", self.groups))
        return self

    def fit_transform(self, df: pd.DataFrame, y: pd.Series) -> pd.DataFrame:
        """Fit on `df` and return its training matrix, with out-of-fold target encodings."""
        self.fit(df, y)
        folds = self._fold_ids(df)
        parts = [b.transform_oof(df, y, folds) for b in self.blocks]
        return self._finalize(self._raw(df, parts))

    def transform(self, df: pd.DataFrame) -> pd.DataFrame:
        if self.vocabulary is None:
            raise NotFittedError("FeaturePipeline.transform called before fit")
        self._require_sources(df)
        chunks = [self._transform_chunk(c) for c in iter_request_chunks(df, DEFAULT_CHUNK_ROWS)]
        if not chunks:
            return self._finalize(self._raw(df, [b.transform(df) for b in self.blocks]))
        return pd.concat(chunks).reindex(df.index)

    def _transform_chunk(self, df: pd.DataFrame) -> pd.DataFrame:
        return self._finalize(self._raw(df, [b.transform(df) for b in self.blocks]))

    def _fold_ids(self, df: pd.DataFrame) -> np.ndarray:
        groups = request_groups(df)
        folds = np.zeros(len(df), dtype=int)
        n_splits = min(self.n_folds, groups.nunique())
        if n_splits < 2:
            return folds
        for i, (_, held) in enumerate(GroupKFold(n_splits=n_splits).split(df, groups=groups)):
            folds[held] = i
        return folds

    def _finalize(self, raw: pd.DataFrame) -> pd.DataFrame:
        assert self.vocabulary is not None
        columns: dict[str, pd.Series] = {}  # built together: adding 76 columns one by one was most of a request's time
        for spec in get_features(self.groups):
            col = raw[spec.name]
            if spec.kind == "cat":
                columns[spec.name] = self.vocabulary.transform_column(spec.name, col)
            elif spec.kind == "bool":
                columns[spec.name] = col.fillna(False).astype("int8")
            else:
                columns[spec.name] = pd.to_numeric(col, errors="coerce").astype("float32")
        return pd.DataFrame(columns, index=raw.index)

    def save(self, directory: str | Path) -> None:
        if self.vocabulary is None:
            raise NotFittedError("Cannot save an unfitted pipeline")
        path = Path(directory)
        path.mkdir(parents=True, exist_ok=True)
        state = {
            "groups": list(self.groups),
            "min_count": self.min_count,
            "n_folds": self.n_folds,
            "signature": self.signature,
            "vocabulary": self.vocabulary.get_state(),
            "blocks": {b.group: b.get_state() for b in self.blocks},
        }
        joblib.dump(state, path / STATE_FILE)

    @classmethod
    def load(cls, directory: str | Path) -> FeaturePipeline:
        state = joblib.load(Path(directory) / STATE_FILE)
        pipeline = cls(state["groups"], state["min_count"], state["n_folds"])
        if pipeline.signature != state["signature"]:
            raise ValueError("Feature spec changed since this pipeline was saved; retrain the model")
        pipeline.vocabulary = CategoryVocabulary.from_state(state["vocabulary"])
        for block in pipeline.blocks:
            block.set_state(state["blocks"][block.group])
        return pipeline
