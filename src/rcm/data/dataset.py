"""Partitioning of the cleaned frame into fit / calib / valid / test_no_clinical.

calib is the last month of the train split. Early stopping and calibration use it; tuning and
final evaluation never do.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from rcm.data.claims_parser import load_claims, save_clean
from rcm.data.schema import (
    PART_CALIB,
    PART_FIT,
    PART_NO_CLINICAL,
    PART_VALID,
    SPLIT_NO_CLINICAL,
    SPLIT_TRAIN,
    SPLIT_VALID,
    SchemaError,
    require_columns,
)
from rcm.data.targets import build_targets


@dataclass(frozen=True)
class Partitions:
    fit: pd.DataFrame
    calib: pd.DataFrame
    valid: pd.DataFrame
    test_no_clinical: pd.DataFrame

    def as_dict(self) -> dict[str, pd.DataFrame]:
        return {
            PART_FIT: self.fit,
            PART_CALIB: self.calib,
            PART_VALID: self.valid,
            PART_NO_CLINICAL: self.test_no_clinical,
        }


def read_clean(path: str, drop: tuple[str, ...] = ()) -> pd.DataFrame:
    """Cleaned frame. `drop` names columns not to load (free-text columns are the bulk of the memory)."""
    if str(path).lower().endswith(".parquet"):
        if not drop:
            return pd.read_parquet(path)
        import pyarrow.parquet as pq

        return pd.read_parquet(path, columns=[c for c in pq.read_schema(path).names if c not in set(drop)])
    return pd.read_csv(path, usecols=(lambda c: c not in set(drop)) if drop else None)


def make_partitions(clean: pd.DataFrame) -> Partitions:
    """Split the cleaned frame; attach y3 / y_cut / y_rej to every partition."""
    require_columns(clean, ("train_eligible", "split", "event_month"), "make_partitions")
    eligible = clean.loc[clean["train_eligible"].astype(bool)]
    train = eligible.loc[eligible["split"] == SPLIT_TRAIN]
    if train.empty:
        raise SchemaError("make_partitions: no eligible rows in the train split")
    months = sorted(train["event_month"].dropna().unique())
    if len(months) < 2:
        raise SchemaError("make_partitions: need at least two train months (one is held out for calibration)")
    calib_month = months[-1]
    parts = {
        PART_FIT: train.loc[train["event_month"] != calib_month],
        PART_CALIB: train.loc[train["event_month"] == calib_month],
        PART_VALID: eligible.loc[eligible["split"] == SPLIT_VALID],
        PART_NO_CLINICAL: eligible.loc[eligible["split"] == SPLIT_NO_CLINICAL],
    }
    with_targets = {name: part.join(build_targets(part)) for name, part in parts.items()}
    return Partitions(**with_targets)


def clean_raw_file(raw_path: str, out_path: str, nrows: int | None = None) -> tuple[str, dict]:
    """Run the one normalization path on a raw file and persist the cleaned frame."""
    clean, issues = load_claims(raw_path, nrows=nrows)
    written = save_clean(clean, out_path)
    return written, issues
