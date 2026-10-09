"""FeatureBlock: the extension point for model features.

To add features: subclass FeatureBlock, declare `group` and `specs`, implement `transform`, and
decorate the class with @register_block. Fitted blocks also implement `fit` and the state methods.
Every block must read only the columns named in its specs' `sources` (the leakage test enforces it).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, ClassVar

import numpy as np
import pandas as pd

from rcm.features.spec import FeatureSpec, get_features


class FeatureBlock(ABC):
    group: ClassVar[str]

    @property
    def specs(self) -> list[FeatureSpec]:
        return get_features([self.group])

    @property
    def names(self) -> list[str]:
        return [s.name for s in self.specs]

    def fit(self, df: pd.DataFrame, y: pd.Series) -> FeatureBlock:
        return self

    @abstractmethod
    def transform(self, df: pd.DataFrame) -> pd.DataFrame:
        """Return exactly the block's feature columns, index-aligned with `df`."""

    def transform_oof(self, df: pd.DataFrame, y: pd.Series, folds: np.ndarray) -> pd.DataFrame:
        """Training-time transform. Stateless blocks and label-free fitted blocks just call transform."""
        return self.transform(df)

    def get_state(self) -> dict[str, Any]:
        return {}

    def set_state(self, state: dict[str, Any]) -> None:
        return None


_REGISTRY: dict[str, type[FeatureBlock]] = {}


def register_block(cls: type[FeatureBlock]) -> type[FeatureBlock]:
    if cls.group in _REGISTRY:
        raise ValueError(f"Feature block for group {cls.group!r} already registered")
    _REGISTRY[cls.group] = cls
    return cls


def block_for(group: str) -> FeatureBlock:
    if group not in _REGISTRY:
        raise KeyError(f"No feature block registered for group {group!r}")
    return _REGISTRY[group]()


def registered_groups() -> list[str]:
    return list(_REGISTRY)
