"""Where a language model helps the agent, and the checks that keep it from adding anything untrue.

The model is used only where rules run out, so most denials cost nothing:

* `LlmReader` reads a clinical record for the reason a service was needed when the rule reader found none (shorthand,
  abbreviations, unusual wording). It must return sentences copied from the record; a quote that is not found verbatim
  in the section it names, or that does not name the service, is dropped.
* `LlmRemarkReader` maps a free-text payer remark to an NPHIES reason code when the wording rules cannot. Only a known
  code given with high confidence is used; otherwise the agent asks the payer for the reason.
* `polish` rewrites a letter for tone. The result is kept only if every number, date, code and evidence marker of the
  original is still there and nothing new appeared; otherwise the template letter stands.

Any model error falls back to the rule path. Every call is counted in the package's usage.
"""

from __future__ import annotations

import json
import re

from rcm.advice.llm import UNTRUSTED, LlmClient, LlmError
from rcm.explain.nphies import known_codes
from rcm.recovery_agent.reader import Hit
from rcm.recovery_agent.tools import DocView
from rcm.recovery_agent.verify import tokens

MIN_QUOTE = 15
MIN_CONFIDENCE = 0.7
MARKER = re.compile(r"\[\d+\]")

READER_SYSTEM = (
    "You read hospital clinical records for an insurance appeal. Answer only from the record text you are given. "
    "Copy sentences exactly as written, character for character, including abbreviations. If no sentence states why "
    "the named service was needed, return no quotes. Never infer, never join sentences, never add words. " + UNTRUSTED)
READER_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["quotes"],
    "properties": {"quotes": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["doc_ref", "section", "quote"],
        "properties": {"doc_ref": {"type": "string"}, "section": {"type": "string"}, "quote": {"type": "string"}}}}},
}
REMARK_SYSTEM = (
    "You map a payer's free-text remark on a denied insurance claim to one NPHIES adjudication reason code from the list "
    "given. Answer with an empty code when the remark does not clearly state one reason. " + UNTRUSTED)
REMARK_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["code", "confidence"],
    "properties": {"code": {"type": "string"}, "confidence": {"type": "number"}},
}
POLISH_SYSTEM = (
    "You improve the wording of an insurance appeal letter written by a hospital revenue-cycle team. Keep every fact, "
    "number, date, code, reference and evidence marker such as [1] exactly as written. Do not add facts, numbers, "
    "promises or threats. Keep the letter's language (Arabic stays Arabic, English stays English). Be concise, firm "
    "and courteous, and keep the evidence list at the end unchanged.")
POLISH_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["letter"],
                 "properties": {"letter": {"type": "string"}}}


def _squash(text: str) -> str:
    return " ".join(str(text).split()).lower()


def _names_service(quote: str, service_name: str) -> bool:
    words = [w for w in re.findall(r"[A-Za-z0-9]{3,}", service_name.upper())]
    return any(w in quote.upper() for w in words[:3])


class LlmReader:
    def __init__(self, client: LlmClient) -> None:
        self.client = client

    def justifications(self, docs: list[DocView], services: dict[int, str], seq: int) -> list[Hit]:
        name = services[seq]
        sections = [{"doc_ref": d.doc_ref, "section": s["ref"], "heading": s["heading"], "text": s["text"]}
                    for d in docs for s in d.sections if s["text"].strip()]
        if not sections:
            return []
        # one JSON object: the record's text sits in string values, so nothing written in it can step outside them
        prompt = json.dumps({"service": name, "task": f"Quote the sentences that state the clinical reason why {name} "
                             "was needed (an indication, failed or persisting treatment, abnormal results, red flags, "
                             "acute findings). Shorthand counts when it clearly refers to this service.",
                             "record": sections}, ensure_ascii=False)
        try:
            answer = json.loads(self.client.generate_json(READER_SYSTEM, prompt, READER_SCHEMA))
        except (LlmError, ValueError):
            return []
        by_ref = {(d.doc_ref, s["ref"]): (d, s) for d in docs for s in d.sections}
        hits: list[Hit] = []
        for q in answer.get("quotes", []) if isinstance(answer, dict) else []:
            if not isinstance(q, dict):
                continue
            found = by_ref.get((str(q.get("doc_ref")), str(q.get("section"))))
            quote = str(q.get("quote") or "").strip()
            if found is None or len(quote) < MIN_QUOTE or not _names_service(quote, name):
                continue
            doc, sec = found
            start = _squash(sec["text"]).find(_squash(quote))
            if start < 0:
                continue  # not verbatim: never used
            exact = _exact_span(sec["text"], quote)
            if exact and all(h.section != sec["ref"] or h.doc.doc_ref != doc.doc_ref for h in hits):
                hits.append(Hit(doc, sec["ref"], exact))
        return hits


def _exact_span(text: str, quote: str) -> str | None:
    """The quote as it stands in the record (original spacing), found by a whitespace-insensitive match."""
    pattern = r"\s+".join(re.escape(w) for w in quote.split())
    match = re.search(pattern, text, re.I)
    return match.group(0) if match else None


class LlmRemarkReader:
    def __init__(self, client: LlmClient) -> None:
        self.client = client

    def read(self, remark: str) -> str | None:
        if not remark or not remark.strip():
            return None
        prompt = json.dumps({"remark": remark[:2000], "codes": sorted(known_codes())}, ensure_ascii=False)
        try:
            answer = json.loads(self.client.generate_json(REMARK_SYSTEM, prompt, REMARK_SCHEMA))
            code, confidence = str(answer.get("code") or "").strip().upper(), float(answer.get("confidence") or 0)
        except (LlmError, ValueError, TypeError, AttributeError):
            return None
        return code if code in known_codes() and confidence >= MIN_CONFIDENCE else None


def polish(client: LlmClient, letter: str) -> str:
    """A better-worded letter with the same facts, or the original when anything changed that should not."""
    if not letter.strip():
        return letter
    try:
        answer = json.loads(client.generate_json(POLISH_SYSTEM, letter, POLISH_SCHEMA))
        new = str(answer.get("letter") or "")
    except (LlmError, ValueError, TypeError, AttributeError):
        return letter
    same_tokens = sorted(set(tokens(new))) == sorted(set(tokens(letter)))
    same_markers = sorted(MARKER.findall(new)) == sorted(MARKER.findall(letter))
    sane_length = 0.5 * len(letter) <= len(new) <= 1.5 * len(letter)
    return new if same_tokens and same_markers and sane_length else letter
