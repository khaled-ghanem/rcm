"""Deterministic checks on model-written advice. Anything that fails is dropped and the standard wording is used.

These checks do not prove the advice is right; they catch the failures a language model makes most often:
wrong shape, wrong language, an invented code or number, a promise about the insurer's decision.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping

from rcm.advice.evidence import CHI_CODE, evidence_text

MAX_HEADLINE, MAX_STEP, MAX_WHY = 120, 200, 200
MAX_STEPS, MAX_WHY_ITEMS = 4, 3
NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
ARABIC_LETTER = re.compile(r"[؀-ۿ]")
LATIN_LETTER = re.compile(r"[A-Za-z]")
LINK_OR_CONTACT = re.compile(r"https?://|www\.|@\w+\.\w+|\b\d{9,}\b", re.IGNORECASE)
PROMISES = (
    "guarantee", "guaranteed", "will be approved", "will be rejected", "will be denied", "definitely", "certainly will",
    "100%", "مضمون", "سيتم قبول", "سيتم رفض", "سيُقبل", "سيُرفض", "بالتأكيد سيتم",
)
_ASCII_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
ARABIC_SHARE = 0.6  # of the letters, in a text that must be Arabic


class Rejected(ValueError):
    """The advice failed a check. The message names the check, never the advice text."""


def parse_advice(raw: str) -> dict:
    try:
        data = json.loads(raw)
    except ValueError:
        raise Rejected("not json") from None
    if not isinstance(data, dict):
        raise Rejected("not an object")
    headline, steps, why = data.get("headline"), data.get("steps"), data.get("why", [])
    if not isinstance(headline, str) or not headline.strip():
        raise Rejected("no headline")
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS or not all(isinstance(s, str) and s.strip() for s in steps):
        raise Rejected("bad steps")
    if not isinstance(why, list) or len(why) > MAX_WHY_ITEMS or not all(isinstance(w, str) and w.strip() for w in why):
        raise Rejected("bad why")
    if len(headline) > MAX_HEADLINE or any(len(s) > MAX_STEP for s in steps) or any(len(w) > MAX_WHY for w in why):
        raise Rejected("too long")
    return {"headline": headline.strip(), "steps": [s.strip() for s in steps], "why": [w.strip() for w in why]}


def _numbers(text: str) -> set[str]:
    return {n.replace(",", ".") for n in NUMBER.findall(text.translate(_ASCII_DIGITS))}


def _texts(advice: Mapping) -> list[str]:
    return [advice["headline"], *advice["steps"], *advice["why"]]


def _language_ok(text: str, lang: str) -> bool:
    arabic, latin = len(ARABIC_LETTER.findall(text)), len(LATIN_LETTER.findall(text))
    if arabic + latin == 0:
        return True
    return arabic / (arabic + latin) >= ARABIC_SHARE if lang == "ar" else arabic == 0


def verify(advice: Mapping, evidence: Mapping) -> None:
    """Raise Rejected unless every check passes. `advice` comes from parse_advice."""
    verify_texts(_texts(advice), evidence)


def verify_texts(texts: list[str], evidence: Mapping) -> None:
    """The checks on any model-written texts (advice, appeal letters): language, links, promises, codes, numbers."""
    allowed = evidence_text(evidence)
    allowed_numbers = _numbers(allowed)
    allowed_codes = set(CHI_CODE.findall(allowed))
    for text in texts:
        if not _language_ok(text, evidence["lang"]):
            raise Rejected("wrong language")
        if LINK_OR_CONTACT.search(text):
            raise Rejected("link or contact detail")
        lowered = text.lower()
        if any(p in lowered for p in PROMISES):
            raise Rejected("promises an insurer decision")
        if set(CHI_CODE.findall(text.upper())) - allowed_codes:
            raise Rejected("unknown reason code")
        if _numbers(text) - allowed_numbers:
            raise Rejected("number not in the evidence")
