"""Template explanations. No language model is involved; the text is fully determined by the inputs."""

from __future__ import annotations

from dataclasses import dataclass, field

from rcm.explain import strings_en as S

MAX_BULLETS = 5
MAX_NEXT_STEPS = 4


@dataclass(frozen=True)
class Explanation:
    headline: str
    bullets: list[str] = field(default_factory=list)
    next_steps: list[str] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)
    footer: str = S.FOOTER


def explain_line(
    light: str,
    p_cut: float | None,
    top_factors: list[dict] | None = None,
    rules_fired: list[dict] | None = None,
    reason_family: str | None = None,
    confidence: str = "medium",
    clinical_quality: str = "ok",
) -> Explanation:
    bullets: list[str] = []
    steps: list[str] = []
    for rule in rules_fired or []:
        bullets.append(rule["message"])
        step = S.NEXT_STEPS.get(rule.get("family", ""))
        if step and step not in steps:
            steps.append(step)
    if reason_family in S.FAMILY_SENTENCES:
        bullets.append(S.FAMILY_SENTENCES[reason_family])
        if S.NEXT_STEPS[reason_family] not in steps:
            steps.append(S.NEXT_STEPS[reason_family])
    if p_cut is not None and light in ("yellow", "red"):
        bullets.append(S.PROBABILITY_BULLET.format(pct=round(p_cut * 100)))
    for factor in top_factors or []:
        bullets.append(S.FACTOR_BULLET.format(label=factor["label"], direction=S.DIRECTION_TEXT[factor["direction"]]))
    if light in ("yellow", "red") and not steps:
        steps.append(S.GENERIC_NEXT_STEP)
    caveats = [S.LOW_CONFIDENCE_CAVEAT] if (confidence == "low" or clinical_quality != "ok") and light != "grey" else []
    return Explanation(
        headline=S.HEADLINES[light], bullets=bullets[:MAX_BULLETS], next_steps=steps[:MAX_NEXT_STEPS], caveats=caveats
    )
