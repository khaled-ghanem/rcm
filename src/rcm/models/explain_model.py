"""Per-line top contributing factors from LightGBM contributions, mapped to readable labels and values."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd

from rcm.explain.lang import DEFAULT_LANGUAGE, strings
from rcm.explain.strings_en import FEATURE_LABELS
from rcm.features.spec import feature_names
from rcm.models.train import TrainedModel

UNLABELLED = "Other factor"
DEFAULT_TOP_FACTORS = 3

# Features a clerk can act on or understand. Structural features (position in the request, request total,
# hour of day...) still drive the model but are not shown because they give no useful direction.
DISPLAY_FEATURES = (
    "service_key", "payer", "department", "icd_category", "icd_present", "text_present", "age", "copay_pct",
    "request_amount", "unit_price", "dup_service_in_request", "dup_position",
    "price_ratio_service", "price_ratio_payer_service", "te_service", "te_payer_service", "te_icd_service", "te_icd_any_min", "te_payer",
)

# What a clerk can change before sending, versus what only describes the situation (who the payer is, how often
# this service was cut in the past). The advice is built from the first kind; the second is shown as context.
ACTIONABLE_FEATURES = frozenset({
    "icd_present", "text_present", "request_amount", "unit_price", "dup_service_in_request", "dup_position",
    "price_ratio_service", "price_ratio_payer_service",
})
KIND_ACTIONABLE, KIND_CONTEXT = "actionable", "context"

_Detail = Callable[[pd.Series, pd.Series, Any], str | None]  # the third: the language's strings module


def _percent(feature: str) -> _Detail:
    return lambda feats, ctx, S: None if pd.isna(feats[feature]) else f"{feats[feature] * 100:.0f}%"


def _ratio(feature: str) -> _Detail:
    return lambda feats, ctx, S: None if pd.isna(feats[feature]) else f"x{feats[feature]:.1f}"


def _number(feature: str, template: str) -> _Detail:
    """`{currency}` in the template is the language's currency name."""
    return lambda feats, ctx, S: None if pd.isna(feats[feature]) else template.format(feats[feature], currency=S.CURRENCY)


def _context(column: str) -> _Detail:
    return lambda feats, ctx, S: None if column not in ctx or pd.isna(ctx[column]) else str(ctx[column])


def _present(feature: str) -> _Detail:
    return lambda feats, ctx, S: S.PRESENT if feats[feature] == 1 else S.MISSING


DETAIL_BUILDERS: dict[str, _Detail] = {
    "service_key": _context("service_name_canonical"), "payer": _context("payer"),
    "department": _context("department"), "icd_category": _context("icd_category"),
    "icd_present": _present("icd_present"), "text_present": _present("text_present"),
    "age": _number("age", "{:.0f}"), "copay_pct": _number("copay_pct", "{:.0f}%"),
    "request_amount": _number("request_amount", "{:,.0f} {currency}"), "unit_price": _number("unit_price", "{:,.0f} {currency}"),
    "price_ratio_service": _ratio("price_ratio_service"), "price_ratio_payer_service": _ratio("price_ratio_payer_service"),
    "te_service": _percent("te_service"), "te_payer_service": _percent("te_payer_service"),
    "te_icd_service": _percent("te_icd_service"), "te_icd_any_min": _percent("te_icd_any_min"),
    "te_payer": _percent("te_payer"),
}


def label_for(feature: str, lang: str = DEFAULT_LANGUAGE) -> str:
    return strings(lang).FEATURE_LABELS.get(feature, UNLABELLED)


def missing_labels(lang: str = DEFAULT_LANGUAGE) -> list[str]:
    return [n for n in feature_names() if n not in strings(lang).FEATURE_LABELS]


def contributions(model: TrainedModel, features: pd.DataFrame) -> pd.DataFrame:
    """Raw-margin contributions of the first 'cut' booster, one column per feature (bias dropped)."""
    booster = model.boosters["cut"][0]
    values = np.asarray(booster.predict(features, num_iteration=booster.best_iteration, pred_contrib=True))
    return pd.DataFrame(values[:, :-1], index=features.index, columns=list(features.columns))


def top_factors(
    model: TrainedModel,
    features: pd.DataFrame,
    k: int = DEFAULT_TOP_FACTORS,
    lang: str = DEFAULT_LANGUAGE,
    context: pd.DataFrame | None = None,
) -> list[list[dict[str, str | float | None]]]:
    """Largest displayable contributions per row, with the value that drove each one when it is safe to show."""
    if len(features) == 0:
        return []
    S = strings(lang)
    contrib = contributions(model, features)
    shown = [c for c in contrib.columns if c in DISPLAY_FEATURES]
    result = []
    for idx, row in contrib[shown].iterrows():
        ranked = row.reindex(row.abs().sort_values(ascending=False).index).head(k * 2)
        items = []
        for name, value in ranked.items():
            if value == 0 or not np.isfinite(value):
                continue
            ctx_row = context.loc[idx] if context is not None and idx in context.index else pd.Series(dtype=object)
            builder = DETAIL_BUILDERS.get(name)
            detail = builder(features.loc[idx], ctx_row, S) if builder else None
            items.append({
                "feature": name, "label": S.FEATURE_LABELS.get(name, UNLABELLED), "detail": detail,
                "direction": "up" if value > 0 else "down", "value": float(value),
                "kind": KIND_ACTIONABLE if name in ACTIONABLE_FEATURES else KIND_CONTEXT,
            })
            if len(items) == k:
                break
        result.append(items)
    return result


__all__ = ["FEATURE_LABELS", "DISPLAY_FEATURES", "ACTIONABLE_FEATURES", "label_for", "missing_labels", "contributions", "top_factors"]
