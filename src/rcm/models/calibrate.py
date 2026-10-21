"""Isotonic calibration of the two heads and derivation of three coherent class probabilities."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression
from sklearn.model_selection import GroupKFold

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


def cross_fit_scores(
    raw_cut: np.ndarray, y_cut: np.ndarray, raw_reject: np.ndarray, y_rej: np.ndarray, groups: np.ndarray, n_splits: int = 2
) -> pd.DataFrame:
    """Calibrated probabilities where every row is scored by calibrators that never saw its request.

    Thresholds chosen on these scores are not inflated by isotonic regression fitting its own data.
    Falls back to in-sample scores when there are too few groups to split.
    """
    index = pd.RangeIndex(len(raw_cut))
    codes, _ = pd.factorize(pd.Series(groups))
    if len(raw_cut) == 0 or codes.max() + 1 < n_splits:
        return Calibrators().fit(raw_cut, y_cut, raw_reject, y_rej).apply(raw_cut, raw_reject, index=index)
    parts = []
    for train, held in GroupKFold(n_splits=n_splits).split(raw_cut, groups=codes):
        cal = Calibrators().fit(raw_cut[train], y_cut[train], raw_reject[train], y_rej[train])
        parts.append(cal.apply(raw_cut[held], raw_reject[held], index=index[held]))
    return pd.concat(parts).reindex(index)
