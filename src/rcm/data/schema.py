"""Column groups and label definitions shared by training, serving and reporting."""

from __future__ import annotations

from enum import IntEnum

import pandas as pd

from rcm.data.claims_parser import LEAKY_COLUMNS

OUTCOME_APPROVED = "approved_full"
OUTCOME_PARTIAL = "approved_partial"
OUTCOME_REJECTED = "rejected"

SPLIT_TRAIN = "train"
SPLIT_VALID = "valid"
SPLIT_NO_CLINICAL = "test_no_clinical"
SPLIT_DROPPED = "dropped"

PART_FIT = "fit"
PART_CALIB = "calib"
PART_VALID = "valid"
PART_NO_CLINICAL = "test_no_clinical"

# Columns kept for grouping, slicing and reporting only. They are never model inputs.
GROUP_COLUMN = "request_key"
TIME_COLUMN = "event_month"
SLICE_COLUMNS = (
    "payer", "service_category", "is_pharmacy", "event_month", "payer_type", "reason_group", "department",
)


class Label(IntEnum):
    APPROVED = 0
    PARTIAL = 1
    REJECTED = 2


OUTCOME_TO_LABEL = {
    OUTCOME_APPROVED: Label.APPROVED,
    OUTCOME_PARTIAL: Label.PARTIAL,
    OUTCOME_REJECTED: Label.REJECTED,
}


class SchemaError(ValueError):
    """Raised when a frame does not have the columns an operation needs."""


def require_columns(df: pd.DataFrame, columns: tuple[str, ...] | list[str], context: str) -> None:
    missing = [c for c in columns if c not in df.columns]
    if missing:
        raise SchemaError(f"{context}: missing columns {missing}")


def is_leaky(column: str) -> bool:
    return column in LEAKY_COLUMNS


def assert_no_leakage(columns: list[str] | tuple[str, ...]) -> None:
    """Fail loudly if any model input column is a post-decision column."""
    leaked = sorted(c for c in columns if is_leaky(c))
    if leaked:
        raise SchemaError(f"Leaky columns used as features: {leaked}")
