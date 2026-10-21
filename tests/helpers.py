"""Builders for tiny cleaned-like frames used in feature tests."""

from __future__ import annotations

import numpy as np
import pandas as pd

DEFAULTS = {
    "payer": "TAWUNIYA", "payer_type": "insurer", "department": "IM", "service_category": "Investigations",
    "service_key": "S1", "grade_class": "B", "grade_key": "B|10|100", "request_suffix": "INV",
    "request_qty": 1.0, "request_amount": 100.0, "copay_pct": 10.0, "cap_sar": 100.0,
    "visit_to_request_hours": 0.1, "is_pharmacy": False, "is_staff_policy": False,
    "icd_category": "E11", "icd_categories": "E11", "age": 40.0, "n_icd": 1, "chief_len": 20, "has_icd": True, "has_text": True,
    "has_age": True, "clinical_defect": False, "request_key": "R1", "dup_service_in_request": False,
    "event_month": "2025-01",
}


def make_frame(rows: list[dict]) -> pd.DataFrame:
    base = pd.Timestamp("2025-01-01 10:00:00")
    records = []
    for i, row in enumerate(rows):
        rec = {**DEFAULTS, "service_dt": base + pd.Timedelta(minutes=i)}
        rec.update(row)
        records.append(rec)
    df = pd.DataFrame(records)
    df["service_dt"] = pd.to_datetime(df["service_dt"])
    return df


def big_request(n: int) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    return make_frame([{"service_key": f"S{rng.integers(50)}", "request_key": "BIG"} for _ in range(n)])
