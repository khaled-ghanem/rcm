"""The single list of model features: name, kind, group and the cleaned-data columns each one reads."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

Kind = Literal["cat", "num", "bool"]

TEXT_COMPONENTS = 20  # SVD components of the complaint text, see TextBlock
TOP_ICD_SLOTS = 30  # multi-hot columns for the most frequent diagnosis categories, see ClinicalBlock

GROUP_CORE = "core"
GROUP_CLINICAL = "clinical"
GROUP_REQUEST = "request"
GROUP_PRICE = "price"
GROUP_TARGET_ENC = "target_enc"
GROUP_TEXT = "text"
ALL_GROUPS = (GROUP_CORE, GROUP_CLINICAL, GROUP_REQUEST, GROUP_PRICE, GROUP_TARGET_ENC, GROUP_TEXT)
DEFAULT_GROUPS = (GROUP_CORE, GROUP_CLINICAL, GROUP_REQUEST, GROUP_PRICE, GROUP_TARGET_ENC)
NO_CLINICAL_GROUPS = (GROUP_CORE, GROUP_REQUEST, GROUP_PRICE)


@dataclass(frozen=True)
class FeatureSpec:
    name: str
    kind: Kind
    group: str
    sources: tuple[str, ...]


def _specs(group: str, kind: Kind, names_sources: dict[str, tuple[str, ...]]) -> list[FeatureSpec]:
    return [FeatureSpec(n, kind, group, s) for n, s in names_sources.items()]


FEATURES: tuple[FeatureSpec, ...] = tuple(
    _specs(GROUP_CORE, "cat", {
        "payer": ("payer",), "payer_type": ("payer_type",), "department": ("department",),
        "service_category": ("service_category",), "service_key": ("service_key",),
        "grade_class": ("grade_class",), "grade_key": ("grade_key",), "request_suffix": ("request_suffix",),
    })
    + _specs(GROUP_CORE, "num", {
        "request_qty": ("request_qty",), "request_amount": ("request_amount",),
        "unit_price": ("request_amount", "request_qty"), "copay_pct": ("copay_pct",), "cap_sar": ("cap_sar",),
        "request_hour": ("service_dt",), "request_weekday": ("service_dt",),
        "visit_to_request_hours": ("visit_to_request_hours",),
    })
    + _specs(GROUP_CORE, "bool", {
        "is_pharmacy": ("is_pharmacy",), "is_staff_policy": ("is_staff_policy",),
        "copay_known": ("copay_pct",), "cap_known": ("cap_sar",),
    })
    + _specs(GROUP_CLINICAL, "cat", {
        "icd_category": ("icd_category",), "icd_block": ("icd_category",),
    })
    + _specs(GROUP_CLINICAL, "num", {
        "age": ("age", "department", "clinical_defect"), "n_icd": ("n_icd", "clinical_defect"), "chief_len": ("chief_len",),
    })
    + [FeatureSpec(f"icd_top_{i:02d}", "bool", GROUP_CLINICAL, ("icd_categories", "clinical_defect"))
       for i in range(1, TOP_ICD_SLOTS + 1)]
    + _specs(GROUP_CLINICAL, "bool", {
        "icd_present": ("has_icd", "clinical_defect"), "text_present": ("has_text", "clinical_defect"),
        "age_present": ("has_age", "clinical_defect"),
    })
    + [FeatureSpec(f"text_svd_{i:02d}", "num", GROUP_TEXT, ("chief_complains", "clinical_defect"))
       for i in range(1, TEXT_COMPONENTS + 1)]
    + _specs(GROUP_REQUEST, "num", {
        "n_lines_in_request": ("request_key",),
        "n_distinct_services_in_request": ("request_key", "service_key"),
        "request_total_amount": ("request_key", "request_amount"),
        "share_of_request_amount": ("request_key", "request_amount"),
        "line_position": ("request_key", "service_dt"),
        "dup_position": ("request_key", "service_key", "service_dt"),
    })
    + _specs(GROUP_REQUEST, "bool", {"dup_service_in_request": ("request_key", "service_key")})
    + _specs(GROUP_PRICE, "num", {
        "price_ratio_service": ("service_key", "request_amount", "request_qty"),
        "price_ratio_payer_service": ("payer", "service_key", "request_amount", "request_qty"),
    })
    + _specs(GROUP_TARGET_ENC, "num", {
        "te_service": ("service_key",), "te_payer_service": ("payer", "service_key"),
        "te_icd_service": ("icd_category", "service_key"), "te_payer": ("payer",),
        "te_icd_any_min": ("icd_categories", "service_key"), "te_icd_any_mean": ("icd_categories", "service_key"),
        "n_service": ("service_key",), "n_payer_service": ("payer", "service_key"),
        "n_icd_service": ("icd_category", "service_key"),
    })
)


def get_features(groups: Iterable[str] | None = None) -> list[FeatureSpec]:
    wanted = set(ALL_GROUPS if groups is None else groups)
    unknown = wanted - set(ALL_GROUPS)
    if unknown:
        raise ValueError(f"Unknown feature groups: {sorted(unknown)}")
    return [f for f in FEATURES if f.group in wanted]


def feature_names(groups: Iterable[str] | None = None) -> list[str]:
    return [f.name for f in get_features(groups)]


def names_of_kind(kind: Kind, groups: Iterable[str] | None = None) -> list[str]:
    return [f.name for f in get_features(groups) if f.kind == kind]
