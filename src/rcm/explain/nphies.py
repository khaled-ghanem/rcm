"""Official NPHIES adjudication-reason names (the CodeSystem published by NPHIES), in English and Arabic.

The dictionary only gives the *name* of a code. What the system can check about it, and what data it would need,
is written in docs/rule_coverage.md.
"""

from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources


@lru_cache(maxsize=1)
def _names() -> dict[str, dict[str, str]]:
    text = resources.files("rcm.explain").joinpath("data/nphies_reasons.json").read_text(encoding="utf-8")
    return json.loads(text)


def known_codes() -> frozenset[str]:
    return frozenset(_names())


def reason_name(code: str | None, lang: str = "en") -> str | None:
    """Official name of an adjudication-reason code, or None for a code the dictionary does not contain.

    Falls back to English when the requested language has no entry for the code.
    """
    entry = _names().get((code or "").strip().upper())
    if not entry:
        return None
    return entry.get(lang) or entry.get("en") or None
