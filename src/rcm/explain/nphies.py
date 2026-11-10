"""Official NPHIES adjudication-reason names (the CodeSystem published by NPHIES), in English and Arabic, and the
technical adjudication-error names (data/nphies_errors.json, from the NPHIES IG package nphies-fs 1.0.0, CC0): an error
means NPHIES itself refused the message before any payer read it ("excluded", not "rejected").

The dictionary only gives the *name* of a code. What the system can check about it, and what data it would need,
is written in docs/reports/rule_coverage.md.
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


@lru_cache(maxsize=1)
def _errors() -> dict[str, str]:
    text = resources.files("rcm.explain").joinpath("data/nphies_errors.json").read_text(encoding="utf-8")
    return json.loads(text)["codes"]


def error_name(code: str | None) -> str | None:
    """The official text of an NPHIES adjudication-error code ("1191": "Missing element: [Patient] within the message")."""
    return _errors().get((code or "").strip())


def is_error_code(code: str | None) -> bool:
    return (code or "").strip() in _errors()
