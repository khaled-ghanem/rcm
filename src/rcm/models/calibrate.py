"""Isotonic calibration of the two heads and derivation of three coherent class probabilities."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression

PROBABILITY_COLUMNS = ["p_approved", "p_partial", "p_reject", "p_cut"]


class Calibrators:
    def __init__(self) -> None:
        self.cut = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0)
        self.reject = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0)
        self.fitted = False

    def fit(self, raw_cut: np.ndarray, y_cut: np.ndarray, raw_reject: np.ndarray, y_rej: np.ndarray) -> Calibrators:
        if len(y_cut) == 0:
            raise ValueError("Cannot calibrate on an empty set")
        self.cut.fit(raw_cut, y_cut)
        self.reject.fit(raw_reject, y_rej)
        self.fitted = True
        return self

    def apply(self, raw_cut: np.ndarray, raw_reject: np.ndarray, index: pd.Index | None = None) -> pd.DataFrame:
        """p_reject <= p_cut always holds; the three class probabilities sum to exactly 1."""
        if not self.fitted:
            raise RuntimeError("Calibrators not fitted")
        n = len(raw_cut)
        if n == 0:
            return pd.DataFrame(columns=PROBABILITY_COLUMNS, index=index, dtype=float)
        p_reject = np.clip(self.reject.predict(raw_reject), 0.0, 1.0)
        p_cut = np.clip(np.maximum(self.cut.predict(raw_cut), p_reject), 0.0, 1.0)
        out = pd.DataFrame(
            {"p_approved": 1.0 - p_cut, "p_partial": p_cut - p_reject, "p_reject": p_reject, "p_cut": p_cut},
            index=index,
        )
        return out
