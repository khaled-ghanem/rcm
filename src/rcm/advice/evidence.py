"""The evidence contract: everything the advice may say about one line, and nothing else.

Built from a stored report line (rules, model factors, reason, template steps). It holds no patient data (no age,
diagnosis, complaint, patient or member id) and no amounts: a model that never sees a fact cannot repeat it.
`signature` is the cache key, so two lines with the same evidence share one piece of advice.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping

from rcm.explain.nphies import reason_name

PROMPT_VERSION = "advice-v1"
P_CUT_STEP = 0.05  # chance of a cut is rounded to this step, so near-identical lines share one cache entry
MAX_FACTORS = 3
CHI_CODE = re.compile(r"\b[A-Z]{2}-\d-\d{1,2}\b")


def _loads(value: object, default):
    if isinstance(value, str) and value:
        try:
            return json.loads(value)
        except ValueError:
            return default
    return default


def _text(value: object) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def build_evidence(line: Mapping, lang: str) -> dict:
    """Evidence for one report line (a row of the lines file, with the `*_json` columns already chosen for `lang`)."""
    factors = _loads(line.get("factors"), [])
    actionable = [f for f in factors if f.get("kind") == "actionable" and f.get("direction") == "up"]
    context = [f for f in factors if f.get("kind") != "actionable" and f.get("direction") == "up"]
    explanation = line.get("explanation") or {}
    code = _text(line.get("reason_code"))
    p_cut = line.get("p_cut")
    return {
        "lang": lang,
        # names in the language of the advice, so Arabic advice does not have to quote English names
        "service": {"code": _text(line.get("service_code")), "name": _text(line.get("service_label")) or _text(line.get("service_name")),
                    "category": _text(line.get("category_label")) or _text(line.get("service_category"))},
        "payer": _text(line.get("payer_label")) or _text(line.get("payer")),
        "department": _text(line.get("department_label")) or _text(line.get("department")),
        "light": line.get("light"),
        "borderline": bool(line.get("borderline")),
        "chance_of_cut_pct": None if p_cut is None or p_cut != p_cut else round(float(p_cut) / P_CUT_STEP) * round(P_CUT_STEP * 100),
        "reason": {"family": _text(line.get("reason_family")), "code": code, "official_name": reason_name(code, lang) if code else None},
        "rules": [{"id": r["id"], "message": r["message"]} for r in line.get("rules") or []],
        "changeable_factors": [{"label": f["label"], "detail": f.get("detail")} for f in actionable[:MAX_FACTORS]],
        "context_factors": [{"label": f["label"], "detail": f.get("detail")} for f in context[:MAX_FACTORS]],
        "data_notes": [str(n) for n in line.get("notes") or []],
        "standard_steps": list(explanation.get("next_steps") or []),
        "standard_caveats": list(explanation.get("caveats") or []),
    }


def signature(evidence: Mapping, model: str) -> str:
    payload = json.dumps({"e": evidence, "m": model, "p": PROMPT_VERSION}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def evidence_text(evidence: Mapping) -> str:
    """Every string and number the advice may legitimately repeat, as one blob for the verifier."""
    return json.dumps(evidence, ensure_ascii=False)
