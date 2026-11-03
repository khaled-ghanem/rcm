"""The clinical reviewer for medical necessity (docs/recovery_change_plan.md C33, C38, C51): a denied line's paper read
against its criteria card, criterion by criterion, as a claims physician reads it.

**The crosswalk.** For each criterion of the card (rcm.recovery_agent.cards): met (the record states it: its sentence,
word for word, and where it is), not met (the record states the opposite: "no red flags", "MRI not indicated") or not
found. A diagnosis criterion is met by a code on the claim. The rules read it today (the same readers as the
sufficiency gate); a language model may read it too (below).

**The verdict, by rule, never by the model** (C33): every group of the card met -> APPEAL_READY; a group whose every
criterion the record contradicts -> VALID_DENIAL; otherwise ASK_DOCTOR when the line is worth a doctor's time (at or
above the organization's floor, C18), else VALID_DENIAL. A payer's own diagnosis condition (C36) is one more group.

**The model, in shadow until it is measured** (C38): before any text leaves the server the patient is taken out
(rcm.recovery_agent.phi); the model returns a status and a quote per criterion; a quote is kept only when it is in the
scrubbed record word for word, else the criterion is "not found" (the model is never asked to rewrite it); the quotes are
put back into the hospital's own words on the server. Its verdict is stored beside the rules' and shown only in a
supervised pilot, labelled as a trial (C51), where the claims physician's verdict on each line is kept as a label.
"""

from __future__ import annotations

import json
import re
from typing import Any

from rcm.advice.llm import UNTRUSTED, LlmClient, LlmError, data_block
from rcm.logging import get_logger
from rcm.recovery_agent import sufficiency
from rcm.recovery_agent.cards import DIAGNOSIS, Choice
from rcm.recovery_agent.phi import Scrubber
from rcm.recovery_agent.router import CRITERIA, DocRequest

log = get_logger(__name__)
APPEAL_READY, ASK_DOCTOR, VALID_DENIAL = "appeal_ready", "ask_doctor", "valid_denial"
VERDICTS = (APPEAL_READY, ASK_DOCTOR, VALID_DENIAL)
MET, NOT_MET, NOT_FOUND, CHECK = "met", "not_met", "not_found", "check"
MODES = ("shadow", "supervised")  # until the release gate (C38) nothing the reviewer writes is shown as its own
REVIEW_SYSTEM = (
    "You help a hospital's claims physician check a denied service against a criteria card. For each criterion, read "
    "the record and answer: met (the record states it), not_met (the record states the opposite) or not_found. For met "
    "and not_met, copy the ONE sentence of the record that shows it, character for character. Never paraphrase, "
    "translate, summarise or combine sentences, and never answer from general knowledge. " + UNTRUSTED)
REVIEW_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["findings"], "properties": {"findings": {
    "type": "array", "maxItems": 20, "items": {"type": "object", "additionalProperties": False,
                                               "required": ["criterion", "status"],
                                               "properties": {"criterion": {"type": "string"},
                                                              "status": {"enum": [MET, NOT_MET, NOT_FOUND]},
                                                              "quote": {"type": "string"}}}}}}


NOT_NEEDED = re.compile(r"\b(?:not|no longer|never)\s+(?:\w+\s+)?(?:indicated|needed|required|necessary|warranted|"
                        r"justified)\b|\bno (?:need|indication) (?:for|of)\b|\bunnecessary\b|غير ضروري|غير مطلوب|لا داعي",
                        re.I)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _contradiction(kind: str, parts: list[tuple[str, str]], name: sufficiency.Name,
                   others: tuple[sufficiency.Name, ...]) -> tuple[str, str] | None:
    """A sentence that states the criterion's opposite: a finding denied ("no red flags", "no neurological deficit"),
    or the service said not to be needed ("MRI not indicated")."""
    for ref, s in parts:
        if kind == "indication":
            if sufficiency._names(s, name, others) and (NOT_NEEDED.search(s) or any(
                    sufficiency._negated(s, m.start()) for m in sufficiency.NEED.finditer(s))):
                return ref, s
            continue
        rx = sufficiency.DETECT.get(kind)
        if rx is None or kind in ("complaint", "duration", "plan", "diagnosis", "quantity", "approval_number",
                                  "result_value", "procedure_done"):
            continue  # an absent complaint or plan is not documented as absent: nothing to contradict
        hits = list(rx.finditer(s))
        if hits and all(sufficiency._negated(s, m.start()) for m in hits):
            return ref, s
    return None


def _diagnosed(codes: list[str], prefixes: list[str]) -> str | None:
    clean = [c.replace(".", "").upper() for c in codes or []]
    for p in prefixes:
        want = p.replace(".", "").upper()
        hit = next((c for c in clean if c.startswith(want)), None)
        if hit:
            return next(c for c in codes if c.replace(".", "").upper() == hit)
    return None


def crosswalk(card: Choice, sections: list[tuple[str, str]], service_name: str, codes: tuple[str | None, ...],
              others: tuple[str, ...], diagnoses: list[str]) -> list[dict[str, Any]]:
    """Each criterion of the card read by the rules: met with its quote, not met with the sentence that contradicts it,
    or not found; a diagnosis criterion read from the claim's codes; the payer's own conditions after them."""
    readable = [c for c in card.criteria if c.get("type") in CRITERIA]
    request = DocRequest("card", "", "", tuple((c["type"],) for c in readable))
    found = {q.key: q for q in sufficiency.assess(request, sections, service_name, codes, None, others).found}
    name = sufficiency.Name.of(service_name, *codes)
    other_names = tuple(sufficiency.Name.of(o) for o in others if o and o != service_name)
    parts = sufficiency.sentences(sections)
    out: list[dict[str, Any]] = []
    for c in card.criteria:
        row = {"key": c["key"], "type": c["type"], "en": c.get("en", ""), "ar": c.get("ar", ""),
               "evidence_en": c.get("evidence_en", ""), "evidence_ar": c.get("evidence_ar", ""),
               "status": NOT_FOUND, "quote": None, "section": None, "by": "rules"}
        if c["type"] == DIAGNOSIS:
            hit = _diagnosed(diagnoses, c.get("codes") or [])
            if hit:
                row.update(status=MET, quote=hit, section="claim", by="claim")
        elif c["type"] in found:
            q = found[c["type"]]
            row.update(status=MET, quote=q.text, section=q.section)
        else:
            against = _contradiction(c["type"], parts, name, other_names)
            if against is not None:
                row.update(status=NOT_MET, quote=against[1][:sufficiency.QUOTE_CHARS], section=against[0])
        out.append(row)
    for p in card.payer:
        row = {"key": f"payer-{p['id']}", "type": p["kind"], "en": p["text"], "ar": p["text"], "evidence_en": p["source"],
               "evidence_ar": p["source"], "status": CHECK, "quote": None, "section": None, "by": "payer"}
        if p["kind"] == "diagnosis":
            hit = _diagnosed(diagnoses, p.get("codes") or [])
            row.update(status=MET if hit else NOT_FOUND, quote=hit, section="claim" if hit else None)
        out.append(row)
    return out


def verdict(card: Choice, findings: list[dict[str, Any]], at_stake: float, floor: float) -> str:
    """APPEAL_READY when every group is met; VALID_DENIAL when a group is contradicted in full, or nothing more can
    be asked below the floor; else ASK_DOCTOR (C33, C18)."""
    status = {f["key"]: f["status"] for f in findings}
    groups = [list(g) for g in card.groups] or [[c["key"]] for c in card.criteria]
    groups += [[f["key"]] for f in findings if f.get("by") == "payer" and f["type"] == "diagnosis"]
    if all(any(status.get(k) == MET for k in g) for g in groups):
        return APPEAL_READY
    if any(g and all(status.get(k) == NOT_MET for k in g) for g in groups):
        return VALID_DENIAL
    return ASK_DOCTOR if at_stake >= floor else VALID_DENIAL


def missing(card: Choice, findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The criteria of the groups with nothing met: what the treating doctor is asked (C35), one per group."""
    status = {f["key"]: f for f in findings}
    out = []
    for g in [list(x) for x in card.groups] or [[c["key"]] for c in card.criteria]:
        if any(status.get(k, {}).get("status") == MET for k in g):
            continue
        for k in g:
            f = status.get(k)
            if f is not None and f["type"] in CRITERIA:
                out.append(f)
                break
    return out


def model_findings(client: LlmClient, card: Choice, sections: list[tuple[str, str]],
                   scrubber: Scrubber) -> dict[str, dict[str, Any]] | None:
    """The model's reading of the criteria the record can show, from the scrubbed record only. A quote is kept when it
    is in that record word for word (then put back into the hospital's words); else the criterion is not found."""
    readable = [c for c in card.criteria if c.get("type") in CRITERIA]
    if not readable:
        return {}
    record = "\n".join(f"[{ref}] {scrubber.scrub(text)}" for ref, text in sections if (text or "").strip())
    if not record:
        return {}
    asked = "\n".join(f"- {c['key']}: {c.get('en', '')}. Evidence: {c.get('evidence_en', '')}" for c in readable)
    try:
        answer = json.loads(client.generate_json(REVIEW_SYSTEM, f"Criteria:\n{asked}\n\nRecord:\n{data_block(record[:20000])}",
                                                 REVIEW_SCHEMA))
    except (LlmError, json.JSONDecodeError, TypeError, AttributeError) as exc:
        log.warning("clinical review by the model failed: %s", type(exc).__name__)
        return None
    keys = {c["key"] for c in readable}
    plain = _norm(record)
    out: dict[str, dict[str, Any]] = {}
    rows = answer.get("findings") if isinstance(answer, dict) else None
    for f in rows if isinstance(rows, list) else []:
        if not isinstance(f, dict) or f.get("criterion") not in keys or f["criterion"] in out:
            continue
        status, quote = f.get("status"), _norm(str(f.get("quote") or ""))
        if status not in (MET, NOT_MET):
            out[f["criterion"]] = {"status": NOT_FOUND, "quote": None, "section": None}
            continue
        if len(quote) < 8 or quote not in plain:  # not the record's own words: dropped, never rewritten
            out[f["criterion"]] = {"status": NOT_FOUND, "quote": None, "section": None, "dropped": True}
            continue
        section = next((ref for ref, text in sections if _norm(scrubber.restore(quote)) in _norm(text)), None)
        out[f["criterion"]] = {"status": status, "quote": scrubber.restore(quote)[:sufficiency.QUOTE_CHARS],
                               "section": section}
    return out


def review(card: Choice, sections: list[tuple[str, str]], service_name: str, codes: tuple[str | None, ...],
           others: tuple[str, ...], diagnoses: list[str], at_stake: float, floor: float,
           client: LlmClient | None = None, scrubber: Scrubber | None = None) -> dict[str, Any]:
    """The reviewer's reading of one line: the card used, the rules' crosswalk and verdict, and, with a model, the
    model's crosswalk and verdict (in shadow, C38)."""
    rules = crosswalk(card, sections, service_name, codes, others, diagnoses)
    out: dict[str, Any] = {"card": card.as_dict(), "findings": rules, "verdict": verdict(card, rules, at_stake, floor),
                           "ask": [f["key"] for f in missing(card, rules)], "read_by": "rules", "model": None}
    if client is not None and scrubber is not None:
        found = model_findings(client, card, sections, scrubber)
        if found is not None:
            merged = [{**f, **found[f["key"]], "by": "model"} if f["key"] in found and f["by"] == "rules" else f
                      for f in rules]
            out["model"] = {"findings": merged, "verdict": verdict(card, merged, at_stake, floor),
                            "read_by": f"model:{getattr(client, 'model', 'model')}",
                            "dropped": sum(1 for v in found.values() if v.get("dropped"))}
    return out


def agreement(labels: list[tuple[str, str]]) -> dict[str, Any]:
    """How often the physician agreed with the reviewer (C38): agree = appeal_ready, ask = ask_doctor, valid =
    valid_denial."""
    same = {"agree": APPEAL_READY, "ask": ASK_DOCTOR, "valid": VALID_DENIAL}
    n = len(labels)
    hits = sum(1 for reviewer, physician in labels if same.get(physician) == reviewer)
    return {"labels": n, "agreed": hits, "rate": round(hits / n, 3) if n else None}
