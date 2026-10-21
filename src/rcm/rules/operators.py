"""Operator registry for rule conditions. Add an operator with @register_operator('name')."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pandas as pd

Operator = Callable[[pd.Series, Any], pd.Series]
_OPERATORS: dict[str, Operator] = {}


def register_operator(name: str) -> Callable[[Operator], Operator]:
    def decorator(func: Operator) -> Operator:
        if name in _OPERATORS:
            raise ValueError(f"Operator {name!r} already registered")
        _OPERATORS[name] = func
        return func

    return decorator


def get_operator(name: str) -> Operator:
    if name not in _OPERATORS:
        raise KeyError(f"Unknown rule operator {name!r}; known: {sorted(_OPERATORS)}")
    return _OPERATORS[name]


def operator_names() -> list[str]:
    return sorted(_OPERATORS)


@register_operator("eq")
def _eq(s: pd.Series, v: Any) -> pd.Series:
    return s == v


@register_operator("ne")
def _ne(s: pd.Series, v: Any) -> pd.Series:
    return (s != v) & s.notna()


@register_operator("in")
def _in(s: pd.Series, v: Any) -> pd.Series:
    return s.isin(list(v))


@register_operator("not_in")
def _not_in(s: pd.Series, v: Any) -> pd.Series:
    return ~s.isin(list(v)) & s.notna()


@register_operator("gt")
def _gt(s: pd.Series, v: Any) -> pd.Series:
    return pd.to_numeric(s, errors="coerce") > v


@register_operator("gte")
def _gte(s: pd.Series, v: Any) -> pd.Series:
    return pd.to_numeric(s, errors="coerce") >= v


@register_operator("lt")
def _lt(s: pd.Series, v: Any) -> pd.Series:
    return pd.to_numeric(s, errors="coerce") < v


@register_operator("lte")
def _lte(s: pd.Series, v: Any) -> pd.Series:
    return pd.to_numeric(s, errors="coerce") <= v


@register_operator("is_true")
def _is_true(s: pd.Series, v: Any = None) -> pd.Series:
    return s.fillna(False).astype(bool)


@register_operator("is_false")
def _is_false(s: pd.Series, v: Any = None) -> pd.Series:
    return ~s.fillna(False).astype(bool)


@register_operator("is_null")
def _is_null(s: pd.Series, v: Any = None) -> pd.Series:
    return s.isna()


@register_operator("not_null")
def _not_null(s: pd.Series, v: Any = None) -> pd.Series:
    return s.notna()


@register_operator("contains")
def _contains(s: pd.Series, v: Any) -> pd.Series:
    """Case-insensitive substring match; a missing value never matches."""
    return s.astype("string").str.contains(str(v), case=False, regex=False).fillna(False)


@register_operator("has_token")
def _has_token(s: pd.Series, v: Any) -> pd.Series:
    """True when the '|'-separated list in the cell has `v` as one of its items (e.g. icd_categories)."""
    wanted = str(v)
    return s.astype("string").str.split("|").map(lambda items: isinstance(items, list) and wanted in items).fillna(False).astype(bool)
