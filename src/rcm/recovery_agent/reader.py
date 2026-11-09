"""Reading the clinical record: which sections justify a service, show an emergency, or record a new condition.

The rules are general clinical language, not the wording of any template:

* a section **justifies** a service when one of its sentences names the service with a statement of need ("X is needed /
  required / indicated / repeated to adjust treatment / the next step", "findings that need X") and that sentence or the
  one before it gives a clinical reason (failed or persisting treatment, abnormal results, red flags, acute findings,
  duration of symptoms). "X requested", "advised", "routine", "continue" are not reasons;
* a section shows an **emergency** when it records an emergent triage level (CTAS 1-3) or an immediate / resuscitation
  assessment, and the words are not negated ("not life-threatening", "no immediate assessment needed"); CTAS 4-5 is
  not an emergency;
* a section records a **new condition** when it says the complaint is new or unrelated to the previous visit.

Service names are swapped for placeholders before sentences are split, so names with dots ("CT. BRAIN") survive.
On real, messy records a language model reads instead (same questions, same evidence ids, verified quotes).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from rcm.recovery_agent.tools import DocView

NEED = re.compile(
    r"§(\d+)§\s+(is|are)\s+(needed|required|indicated|repeated|prescribed|planned|the next step|necessary|essential)"
    r"|need[s]?\s+§(\d+)§|§(\d+)§\s+(to|in order to)\s+(assess|evaluate|exclude|guide|adjust)", re.I)
REASON = re.compile(
    r"despite|no improvement|without improvement|did not (reach|respond|improve)|not respond|failed|failure|persist|"
    r"worsen|progressive|abnormal|flagged|out of range|elevated|red flag|weakness|numbness|weight loss|night pain|deficit|"
    r"indication|tenderness|limitation|radiolucen|pulpal|carious|acute|injury|fracture|bleeding|new symptoms|"
    r"specialist assessment|symptoms? (of|for)|for \d+ (days|weeks|months)|first-line|uncontrolled|\(reference\b", re.I)
EMERGENCY = re.compile(r"\bCTAS\s*[123]\b|\bemergent\b|resuscitat|immediate assessment|life[- ]threatening|\bunstable\b", re.I)
NEW_CONDITION = re.compile(r"new (complaint|problem|condition|symptoms)|unrelated to the previous|different (condition|complaint|site)", re.I)
EMPTY = re.compile(r"^\s*(not recorded|nil|none|n/?a|-)?\s*\.?\s*$", re.I)
SENTENCE = re.compile(r"(?<=[.!?;])\s+")
MIN_NAME_TOKENS = 0.6


@dataclass
class Hit:
    doc: DocView
    section: str
    quote: str


def _placeholders(text: str, services: dict[int, str]) -> str:
    for seq, name in sorted(services.items(), key=lambda kv: -len(kv[1])):
        if name:
            text = re.sub(re.escape(name), f" §{seq}§ ", text, flags=re.I)
    return text


def verbatim_window(text: str, name: str) -> str:
    """The sentence naming `name` and the one before it, copied exactly from `text` (a quote must be verbatim)."""
    at = text.upper().find(name.upper())
    if at < 0:
        return text
    bounds = [m.end() for m in re.finditer(r"[.;]\s+", text[:at])]
    start = bounds[-2] if len(bounds) >= 2 else 0
    end_match = re.search(r"\.(\s|$)", text[at + len(name):])
    end = at + len(name) + end_match.end() if end_match else len(text)
    return text[start:end].strip()


def justifications(docs: list[DocView], services: dict[int, str], seq: int) -> list[Hit]:
    """Sections that justify service `seq` (services: seq -> name of every service of the claim)."""
    out = []
    for doc in docs:
        for sec in doc.sections:
            sentences = SENTENCE.split(_placeholders(sec["text"], services))
            for i, sentence in enumerate(sentences):
                for match in NEED.finditer(sentence):
                    named = next((g for g in (match.group(1), match.group(4), match.group(5)) if g), None)
                    if named is None or int(named) != seq:
                        continue
                    context = sentence if i == 0 else f"{sentences[i - 1]} {sentence}"
                    if REASON.search(context):
                        out.append(Hit(doc, sec["ref"], verbatim_window(sec["text"], services[seq])))
                        break
    return _unique(out)


def emergencies(docs: list[DocView]) -> list[Hit]:
    """Sections that record an emergency, with the same negation rule as the paper gate ("not life-threatening")."""
    # imported here: sufficiency -> verify -> playbooks -> reader would close a loop at module load
    from rcm.recovery_agent.sufficiency import SPLIT, _negated

    def emergent(text: str) -> bool:
        return any(not _negated(s, m.start()) for s in SPLIT.split(text) for m in EMERGENCY.finditer(s))

    return _unique([Hit(d, s["ref"], s["text"]) for d in docs for s in d.sections if emergent(s["text"])])


def new_conditions(docs: list[DocView]) -> list[Hit]:
    return _unique([Hit(d, s["ref"], s["text"]) for d in docs for s in d.sections if NEW_CONDITION.search(s["text"])])


def has_content(doc: DocView) -> bool:
    """A document that records something (a clinical note whose history is "Not recorded" does not count)."""
    if doc.doc_type == "clinical_note":
        history = next((s for s in doc.sections if "history" in s["heading"].lower()), None)
        return history is not None and not EMPTY.match(history["text"])
    return any(not EMPTY.match(s["text"]) for s in doc.sections)


def chief_complaint(doc: DocView) -> str:
    sec = next((s for s in doc.sections if "complaint" in s["heading"].lower()), None)
    return sec["text"] if sec else ""


def _unique(hits: list[Hit]) -> list[Hit]:
    seen, out = set(), []
    for h in hits:
        key = (h.doc.doc_ref, h.section)
        if key not in seen:
            seen.add(key)
            out.append(h)
    return out
