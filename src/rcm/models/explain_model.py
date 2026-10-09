"""Per-line top contributing factors from LightGBM contributions, mapped to human labels."""

from __future__ import annotations

import pandas as pd

from rcm.features.spec import feature_names
from rcm.models.train import TrainedModel

FEATURE_LABELS: dict[str, str] = {
    "payer": "Insurance company", "payer_type": "Type of payer", "department": "Department",
    "service_category": "Service category", "service_key": "The requested service",
    "grade_class": "Policy class", "grade_key": "Policy class and co-pay terms", "request_suffix": "Request type",
    "request_qty": "Requested quantity", "request_amount": "Requested amount", "unit_price": "Price per unit",
    "copay_pct": "Co-payment percentage", "cap_sar": "Policy cap", "request_hour": "Hour of request",
    "request_weekday": "Day of the week", "visit_to_request_hours": "Time from visit to request",
    "is_pharmacy": "Pharmacy item", "is_staff_policy": "Staff policy", "copay_known": "Co-payment known",
    "cap_known": "Policy cap known", "icd_category": "Diagnosis group", "icd_block": "Diagnosis chapter",
    "age": "Patient age", "n_icd": "Number of diagnoses documented", "chief_len": "Length of documented complaint",
    "icd_present": "Diagnosis documented", "text_present": "Complaint documented", "age_present": "Age documented",
    "n_lines_in_request": "Number of lines in the request",
    "n_distinct_services_in_request": "Number of distinct services in the request",
    "request_total_amount": "Total amount of the request", "share_of_request_amount": "Share of the request amount",
    "line_position": "Position of the line in the request", "dup_position": "Repeated service in the request",
    "dup_service_in_request": "Service appears more than once in the request",
    "price_ratio_service": "Price compared with the usual price",
    "price_ratio_payer_service": "Price compared with the usual price for this payer",
    "te_service": "Historical cut rate for this service",
    "te_payer_service": "Historical cut rate for this service with this payer",
    "te_icd_service": "Historical cut rate for this service with this diagnosis",
    "te_payer": "Historical cut rate for this payer", "n_service": "How often this service was seen",
    "n_payer_service": "How often this service was seen with this payer",
    "n_icd_service": "How often this service was seen with this diagnosis",
}

# Raw category values are never shown, so factors for these features carry no direction detail beyond up/down.
UNLABELLED = "Other factor"


def label_for(feature: str) -> str:
    return FEATURE_LABELS.get(feature, UNLABELLED)


def missing_labels() -> list[str]:
    return [n for n in feature_names() if n not in FEATURE_LABELS]


def contributions(model: TrainedModel, features: pd.DataFrame) -> pd.DataFrame:
    """Raw-margin contributions of the first 'cut' booster, one column per feature (bias dropped)."""
    booster = model.boosters["cut"][0]
    values = booster.predict(features, num_iteration=booster.best_iteration, pred_contrib=True)
    return pd.DataFrame(values[:, :-1], index=features.index, columns=list(features.columns))


def top_factors(model: TrainedModel, features: pd.DataFrame, k: int = 5) -> list[list[dict[str, str | float]]]:
    if len(features) == 0:
        return []
    contrib = contributions(model, features)
    result = []
    for _, row in contrib.iterrows():
        ranked = row.reindex(row.abs().sort_values(ascending=False).index).head(k)
        result.append([
            {"feature": name, "label": label_for(name), "direction": "up" if value > 0 else "down", "value": float(value)}
            for name, value in ranked.items() if value != 0
        ])
    return result
