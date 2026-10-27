"""Template explanations. No language model is involved; the text is fully determined by the inputs."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from rcm.decision.composer import INTERNAL_MIN_APPROVAL
from rcm.explain.lang import DEFAULT_LANGUAGE, strings
from rcm.explain.nphies import reason_name

MAX_BULLETS = 5
MAX_NEXT_STEPS = 4


@dataclass(frozen=True)
class Explanation:
    headline: str
    bullets: list[str] = field(default_factory=list)
    next_steps: list[str] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)
    footer: str = ""


def _factor_bullet(S, factor: dict) -> str:
    direction = S.DIRECTION_TEXT[factor["direction"]]
    if factor.get("detail"):
        return S.FACTOR_DETAIL_BULLET.format(label=factor["label"], detail=factor["detail"], direction=direction)
    return S.FACTOR_BULLET.format(label=factor["label"], direction=direction)


def _reason_bullet(S, family: str, code: str | None, lang: str) -> str:
    """Hand-written sentence for the code if there is one, else the official NPHIES name, else the family sentence."""
    if code in S.CODE_SENTENCES:
        return S.CODE_SENTENCES[code]
    official = reason_name(code, lang)
    if official and code != family:
        return S.OFFICIAL_REASON_SENTENCE.format(code=code, name=official)
    return S.FAMILY_SENTENCES[family]


def explain_line(
    light: str,
    p_cut: float | None,
    top_factors: list[dict] | None = None,
    rules_fired: list[dict] | None = None,
    reason_family: str | None = None,
    confidence: str = "medium",
    clinical_quality: str = "ok",
    service_category: str | None = None,
    lang: str = DEFAULT_LANGUAGE,
    assessment: str = "scored",
    borderline: bool = False,
    reason_code: str | None = None,
    internal: bool = False,
    internal_approval_rate: float | None = None,
) -> Explanation:
    S = strings(lang)
    not_assessed = assessment == "not_assessed"
    if not_assessed and light == "grey":
        return Explanation(
            headline=S.NOT_ASSESSED_HEADLINE, bullets=[S.NOT_ASSESSED_BULLET], next_steps=[S.NOT_ASSESSED_STEP],
            footer=S.FOOTER,
        )
    if not_assessed:  # a rule or an implausible value flagged the line; the model has nothing to add
        p_cut, top_factors, reason_family, reason_code, borderline = None, None, None, None, False
    bullets: list[str] = []
    steps: list[str] = []

    def add_step(step: str | None) -> None:
        if step and step not in steps:
            steps.append(step)

    for rule in rules_fired or []:
        bullets.append(rule["message"])
        if rule.get("action") != "info":  # an info rule's message is the whole note; its family step would not fit it
            add_step(S.NEXT_STEPS.get(rule.get("family", "")))
    if reason_family is not None and reason_family in S.FAMILY_SENTENCES:
        bullets.append(_reason_bullet(S, reason_family, reason_code, lang))
        add_step(S.NEXT_STEPS[reason_family])
    if p_cut is not None and (light in ("yellow", "red") or borderline):
        bullets.append(S.PROBABILITY_BULLET.format(pct=round(p_cut * 100)))
    if borderline:
        bullets.append(S.BORDERLINE_BULLET)
    if internal:
        bullets.append(S.INTERNAL_BULLET)
        if internal_approval_rate is not None and not np.isnan(internal_approval_rate):
            bullets.append(S.INTERNAL_RATE_BULLET.format(pct=round(internal_approval_rate * 100)))
            if light == "yellow" and internal_approval_rate < INTERNAL_MIN_APPROVAL and not steps:
                add_step(S.INTERNAL_LOW_STEP)
    elif not_assessed:
        bullets.append(S.NOT_ASSESSED_BULLET)
        add_step(S.NOT_ASSESSED_STEP)
    bullets.extend(_factor_bullet(S, f) for f in top_factors or [])
    if borderline and not steps:
        add_step(S.BORDERLINE_STEP)
    if light in ("yellow", "red") and not steps:
        category_step = S.CATEGORY_NEXT_STEPS.get((service_category or "").strip().lower())
        add_step(category_step or S.GENERIC_NEXT_STEP)
    caveats = [S.LOW_CONFIDENCE_CAVEAT] if (confidence == "low" or clinical_quality != "ok") and light != "grey" and not internal else []
    if light in ("yellow", "red") and not internal:
        caveats.append(S.HISTORY_CAVEAT)  # history-dependent cuts are invisible to a line-level model
    headline = S.BORDERLINE_HEADLINE if borderline and light in ("green", "yellow") else S.HEADLINES[light]
    if internal and light == "green":
        headline = S.INTERNAL_HEADLINE
    return Explanation(
        headline=headline, bullets=bullets[:MAX_BULLETS], next_steps=steps[:MAX_NEXT_STEPS],
        caveats=caveats, footer=S.FOOTER,
    )
