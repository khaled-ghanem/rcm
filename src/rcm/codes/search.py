"""One search over both code systems a Saudi claim uses: ICD-10-AM for diagnoses, SBS V3 for services and procedures.

Every suggestion has the same shape wherever it is shown (code search, dictation): the code, its system, the official
English description (so a doctor who does not know the code can read what it means), how sure the matcher is
(`confidence` high / medium / low, by the rule measured on the SBS labelled sets, and `score`, the share of the phrase
the code explains), and `doctor_approved`, which starts False: nothing is used until a person ticks it.
"""

from __future__ import annotations

from pathlib import Path

from rcm.codes.icd import CODE_TYPE as ICD_TYPE
from rcm.codes.icd import icd_catalog, icd_matcher
from rcm.codes.matcher import Candidate, default_matcher

SBS_TYPE = "SBS"
SYSTEMS = {"icd10am": ICD_TYPE, "sbs": SBS_TYPE}
MIN_ALTERNATIVE = 0.75


class CatalogMissing(RuntimeError):
    """The ICD-10-AM catalogue has not been built on this server (ml/build_icd10am.py)."""


def _suggestion(c: Candidate, code_type: str, confidence: str) -> dict:
    return {"code": c.code, "code_type": code_type, "official_english_description": c.description,
            "block_title": c.block_title or None, "confidence": confidence, "score": round(c.coverage, 3),
            "doctor_approved": False}


def suggest(phrase: str, system: str, icd_path: str | Path, k: int = 5, category: str | None = None) -> dict:
    """{system, code_type, confidence, catalog, suggestions, specify} for a phrase. `confidence` is the first
    suggestion's; `specify` holds, for an unspecified first ICD-10-AM code, the more specific codes to offer."""
    phrase = str(phrase or "")[:300]
    if system == "icd10am":
        matcher = icd_matcher(icd_path)
        if matcher is None:
            raise CatalogMissing("the ICD-10-AM catalogue is not built on this server")
        cands = matcher.search(phrase, k)
        level = matcher.confidence(cands)
        meta = matcher.icd.meta
        catalog_info = {"origin": meta.get("origin"), "edition": meta.get("edition"), "source": meta.get("source")}
        # an unspecified first code comes with the codes that would say more, for the doctor to pick in one click
        specify = [_suggestion(c, ICD_TYPE, "low") for c in matcher.specify(cands[0].code, phrase)] if cands else []
    elif system == "sbs":
        sbs = default_matcher()
        cands = sbs.search(phrase, category, k)
        level = sbs.confidence(cands)
        catalog_info = {"origin": "official", "edition": "SBS V3", "source": "Council of Health Insurance"}
        specify = []
    else:
        raise ValueError(f"unknown code system {system!r}")
    # the first suggestion carries the matcher's confidence; the others are alternatives (never "high"), shown when they
    # are of the first one's family (ICD category, SBS stem) or explain most of the phrase: "Unstable hip" is no
    # alternative to "unstable angina", nor "Essential tremor" to "essential hypertension"
    family = 3 if system == "icd10am" else 5
    out = [_suggestion(c, SYSTEMS[system], level if i == 0 else ("medium" if level == "high" else level))
           for i, c in enumerate(cands)
           if i == 0 or c.code[:family] == cands[0].code[:family] or c.coverage >= MIN_ALTERNATIVE]
    return {"system": system, "code_type": SYSTEMS[system], "confidence": level, "catalog": catalog_info,
            "suggestions": out, "specify": specify}


def validate_icd(code: str, icd_path: str | Path) -> dict:
    icd = icd_catalog(icd_path)
    if icd is None:
        raise CatalogMissing("the ICD-10-AM catalogue is not built on this server")
    return {**icd.validate(code), "code_type": ICD_TYPE, "catalog": {"origin": icd.meta.get("origin"),
                                                                       "edition": icd.meta.get("edition")}}
