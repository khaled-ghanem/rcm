"""Prompts. Kept in one place so a change is one reviewed diff, and PROMPT_VERSION in evidence.py changes with it."""

from __future__ import annotations

import json

from rcm.advice.evidence import (
    evidence_text,  # noqa: F401  (re-exported for callers building their own prompts)
)

LANGUAGE_NAME = {"en": "English", "ar": "Arabic"}

WRITER_SYSTEM = """You help hospital billing staff fix a claim line BEFORE it is sent to the insurer.
You are given EVIDENCE about one line as JSON. Write short, practical advice using only that evidence.

Rules:
- Use only facts in the EVIDENCE. Never invent codes, numbers, policies, deadlines or clinical details.
- "changeable_factors" are things staff can change before sending: build the steps around them and around "standard_steps".
- "context_factors" only describe the situation: mention them at most once, as background, never as an action.
- The result is advisory. Never promise approval or rejection. Say "may", "could", "likely" about the insurer.
- Do not mention patients, and do not ask for personal data.
- Write in the language named in EVIDENCE.lang.
- Answer with JSON only: {"headline": string (max 120 chars), "steps": [1 to 4 strings, each max 200 chars, each starting with a verb],
  "why": [0 to 3 strings explaining what in the evidence led to this advice, each max 200 chars]}."""

JUDGE_SYSTEM = """You check advice written for a hospital billing clerk against its EVIDENCE.
Answer with JSON only: {"grounded": boolean, "problems": [strings]}.
"grounded" is true only if every statement in the ADVICE is supported by the EVIDENCE, nothing is invented
(codes, numbers, policies, clinical claims), nothing promises an insurer decision, and the steps are practical."""


def writer_prompt(evidence: dict) -> str:
    return "EVIDENCE:\n" + json.dumps(evidence, ensure_ascii=False, indent=1) + f"\n\nWrite the advice in {LANGUAGE_NAME.get(evidence['lang'], 'English')}."


def judge_prompt(evidence: dict, advice: dict) -> str:
    return ("EVIDENCE:\n" + json.dumps(evidence, ensure_ascii=False, indent=1)
            + "\n\nADVICE:\n" + json.dumps(advice, ensure_ascii=False, indent=1))
