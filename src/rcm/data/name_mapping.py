"""Match typed or uploaded names (payer, department, service) to the names the model was trained on.

Order of trust, for a name that is not already a known name:

1. a saved alias of the tenant (an operator chose the target, so it is the strongest evidence);
2. a formatting-only match: the same name after case, spacing, punctuation and Arabic letter variants
   are ignored. This is lossless, so it is applied automatically (and reported in the line's notes);
3. nothing else. "Similar" names (difflib) are only SUGGESTED to a person, never applied.

An ambiguous formatting match (two different known names that normalize the same) is not applied.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass

import pandas as pd

from rcm.data.claims_parser import payer_type
from rcm.data.membership import is_in
from rcm.models.reference import NAME_FIELDS, ReferenceProfile

FIELDS = tuple(NAME_FIELDS)  # payer, department, service
MAPPED_FROM_PREFIX = "mapped_from_"
MAPPED_FROM_COLUMNS = tuple(f"{MAPPED_FROM_PREFIX}{f}" for f in FIELDS)
HOW_ALIAS, HOW_NORMALIZED = "alias", "normalized"

_ARABIC_MARKS = re.compile("[ً-ْٰـ]")  # harakat, superscript alef, tatweel
_ARABIC_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه"})
_SEPARATORS = re.compile(r"[\W_]+", re.UNICODE)


def normalize_key(value: object) -> str:
    """Case, spacing, punctuation and Arabic letter-variant insensitive form of a name ('' for missing)."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    text = unicodedata.normalize("NFKC", str(value)).upper()
    text = _ARABIC_MARKS.sub("", text).translate(_ARABIC_FOLD)
    return " ".join(_SEPARATORS.sub(" ", text).split())


def normalized_lookup(known: Iterable[str]) -> dict[str, str]:
    """normalized form -> the one known name that has it. Forms shared by several known names are dropped."""
    grouped: dict[str, list[str]] = {}
    for name in known:
        grouped.setdefault(normalize_key(name), []).append(name)
    return {form: names[0] for form, names in grouped.items() if form and len(names) == 1}


@dataclass(frozen=True)
class Match:
    target: str
    how: str  # HOW_ALIAS or HOW_NORMALIZED


def match_name(value: str, lookup: Mapping[str, str], aliases: Mapping[str, str], known: AbstractSet[str]) -> Match | None:
    """The known name for `value`, or None. An alias whose target is no longer known is ignored."""
    form = normalize_key(value)
    if not form:
        return None
    alias_target = aliases.get(form)
    if alias_target is not None and alias_target in known:
        return Match(alias_target, HOW_ALIAS)
    target = lookup.get(form)
    return Match(target, HOW_NORMALIZED) if target is not None else None


def _present(values: pd.Series) -> pd.Series:
    return values.notna() & values.astype("string").str.strip().ne("").fillna(False)


def _lookup(profile: ReferenceProfile, field: str) -> dict[str, str]:
    """`normalized_lookup` of a field's known names, built once per loaded profile (thousands of names)."""
    cache = profile.__dict__.setdefault("_name_lookups", {})
    if field not in cache:
        cache[field] = normalized_lookup(profile.known_set(field))
    return cache[field]


def apply_name_mapping(
    clean: pd.DataFrame, profile: ReferenceProfile | None, aliases: Mapping[str, Mapping[str, str]] | None = None
) -> pd.DataFrame:
    """Copy of `clean` where unseen names are replaced by their matched known name (see the module docstring).

    Each replaced column gets a `mapped_from_<field>` column holding the original text (else ''), so the
    notes can say what happened. A new payer also gets its `payer_type` recomputed. Works on the unique
    values only, so it costs almost nothing on a large upload.
    """
    out = clean.copy()
    for field in FIELDS:
        out[f"{MAPPED_FROM_PREFIX}{field}"] = ""
    if profile is None or len(out) == 0:
        return out
    for field, column in NAME_FIELDS.items():
        known = profile.known_set(field)
        if not known:
            continue
        values = out[column]
        candidates = values[_present(values) & ~is_in(values, known)].astype(str).unique()
        if len(candidates) == 0:
            continue
        lookup, field_aliases = _lookup(profile, field), (aliases or {}).get(field, {})
        replacement = {}
        for value in candidates:
            found = match_name(value, lookup, field_aliases, known)
            if found is not None:
                replacement[value] = found.target
        if not replacement:
            continue
        hit = is_in(values, set(replacement))
        out.loc[hit, f"{MAPPED_FROM_PREFIX}{field}"] = values[hit].astype(str)
        out[column] = values.where(~hit, values.astype(str).map(replacement))
        if field == "payer":
            out.loc[hit, "payer_type"] = out.loc[hit, "payer"].map(payer_type)
    return out


def unresolved_names(
    clean: pd.DataFrame, profile: ReferenceProfile, aliases: Mapping[str, Mapping[str, str]] | None = None
) -> list[dict]:
    """Names still unknown after `apply_name_mapping`, most frequent first, each with suggestions.

    This is what an operator has to decide on: pick the right known name, or leave the line unassessed.
    """
    mapped = apply_name_mapping(clean, profile, aliases)
    checks = profile.check(mapped)
    counts: Counter = Counter()
    for field, column in NAME_FIELDS.items():
        for value in mapped.loc[checks[f"novel_{field}"], column].astype(str):
            counts[(field, value)] += 1
    return [
        {"field": field, "name": name, "lines": lines, "suggestions": profile.suggest(field, name)}
        for (field, name), lines in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


def search_known(
    profile: ReferenceProfile, field: str, query: str = "", limit: int = 50, service_codes: Mapping[str, Sequence[str]] | None = None
) -> list[dict]:
    """Options for a dropdown: known names containing `query` (name or, for services, a service code).

    Matching ignores case, spacing and punctuation. Names that START with the query come first, then the
    rest alphabetically, so typing narrows the list the way a person expects.
    """
    if field not in FIELDS:
        raise ValueError(f"unknown field {field!r}; expected one of {FIELDS}")
    limit = max(1, min(limit, 200))
    needle = normalize_key(query)
    codes = service_codes or {}
    rows = []
    for name in profile.known.get(field, []):
        form = normalize_key(name)
        code_forms = [normalize_key(c) for c in codes.get(name, ())] if field == "service" else []
        if needle and needle not in form and not any(needle in c for c in code_forms):
            continue
        starts = bool(needle) and (form.startswith(needle) or any(c.startswith(needle) for c in code_forms))
        rows.append((not starts, name))
    rows.sort()
    out = []
    for _, name in rows[:limit]:
        option: dict = {"value": name}
        if field == "service":
            option["codes"] = sorted(codes.get(name, ()))[:5]
            option["category"] = profile.service_category.get(name)
        out.append(option)
    return out


def codes_by_service(service_code_map: Mapping[str, str]) -> dict[str, list[str]]:
    """Invert ServiceCode -> service name into name -> codes."""
    grouped: dict[str, list[str]] = {}
    for code, name in service_code_map.items():
        grouped.setdefault(name, []).append(code)
    return grouped
