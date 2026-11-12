"""NPHIES messages in: the payers' answers (ClaimResponse) and requests for information (CommunicationRequest), read
from the FHIR JSON every provider already receives, into the claims on file.

The cheapest real feed of a hospital (docs/DECISIONS.md): no CSV schema to fill. Accepted: one resource, a message
Bundle (claim-response, communication-request), a poll-response Bundle holding message Bundles, a JSON array of any of
these, or NDJSON (one per line). Shapes follow the published NPHIES Financial Services IG (nphies-fs 1.0.0, the
examples in tests/data/nphies):

* `ClaimResponse.request.identifier.value` is the claim's own identifier, matched to `claims.claim_ref`;
* each item's outcome is the `extension-adjudication-outcome` (approved | partial | rejected | pended | not-required),
  else the response's own; its amounts are the adjudication categories (`eligible` is what the payer recognises,
  before the patient's share; `benefit` is what the payer itself pays; `approved-quantity` the quantity). The
  approved amount stored is the one on the same basis as the item's claimed amount: `benefit` when the hospital's
  sheet gave that amount without the patient's share (`rcm.claims.money.payer_only`), else `eligible`, so the
  shortfall is never the patient's share; its reasons are `adjudication.reason` codes from the
  NPHIES adjudication-reason list (MN-1-1, BE-1-4 ...); the payer's words are the `processNote`s the item points at;
* a CommunicationRequest `about` a claim, with its `payload` text, is the payer asking for information.

Only those fields are read: the Patient, Coverage and Organization resources of a message are never looked at, so no
patient data reaches the database. An answer about a claim not on file (or of another branch) is counted, not stored;
an answer already stored is not stored twice; a pended item is not an answer yet. Prior-authorization responses are
counted and left for the approvals upload.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from rcm.admin import branches
from rcm.claims import money
from rcm.db.models import AuditLog
from rcm.db.world_models import Claim, ClaimDecision, ClaimItem
from rcm.world.kb import KbError, _guard_upload

OUTCOME_EXT = "extension-adjudication-outcome"
OUTCOMES = {"approved": "approved", "partial": "partial", "rejected": "denied"}  # NPHIES -> claim_decisions.outcome
NOT_ANSWERS = ("pended", "not-required")
REASON_SYSTEM = "http://nphies.sa/terminology/CodeSystem/adjudication-reason"
MAX_EXAMPLES = 5


@dataclass
class ItemAnswer:
    claim_ref: str
    item_seq: int
    outcome: str  # approved | partial | denied
    approved_amount: float
    approved_qty: float | None
    reason_codes: list[str]
    remark: str | None
    decided_on: date
    response_id: str
    benefit: float | None = None  # what the payer itself pays (after the patient's share), when the response says


@dataclass
class InfoRequest:
    claim_ref: str
    text: str
    requested_on: date | None
    request_id: str


@dataclass
class Messages:
    answers: list[ItemAnswer] = field(default_factory=list)
    requests: list[InfoRequest] = field(default_factory=list)
    skipped: dict[str, int] = field(default_factory=dict)  # what was read but is not an answer: kind -> count

    def skip(self, kind: str) -> None:
        self.skipped[kind] = self.skipped.get(kind, 0) + 1


def _documents(content: bytes) -> list[dict]:
    text = content.decode("utf-8-sig").strip()
    if not text:
        raise KbError("the file is empty")
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        try:
            parsed = [json.loads(line) for line in text.splitlines() if line.strip()]
        except json.JSONDecodeError as exc:
            raise KbError(f"not FHIR JSON or NDJSON (line {exc.lineno})") from None
    docs = parsed if isinstance(parsed, list) else [parsed]
    if not all(isinstance(d, dict) for d in docs):
        raise KbError("every message must be a FHIR resource (a JSON object)")
    return docs


def _resources(doc: dict):
    """Every resource of a document, opening Bundles (a poll-response holds message Bundles)."""
    if doc.get("resourceType") == "Bundle":
        for entry in doc.get("entry") or []:
            if isinstance(entry, dict) and isinstance(entry.get("resource"), dict):
                yield from _resources(entry["resource"])
    else:
        yield doc


def _code(concept: dict | None) -> str | None:
    for coding in (concept or {}).get("coding") or []:
        if coding.get("code"):
            return str(coding["code"])
    return None


def _day(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def _outcome(extensions) -> str | None:
    for ext in extensions or []:
        if str(ext.get("url", "")).endswith(OUTCOME_EXT):
            return _code(ext.get("valueCodeableConcept"))
    return None


def _identifier(ref: dict | None) -> str | None:
    value = ((ref or {}).get("identifier") or {}).get("value")
    if value:
        return str(value).strip()
    reference = str((ref or {}).get("reference") or "")
    return reference.rsplit("/", 1)[-1] or None


def _item_answer(response: dict, item: dict, claim_ref: str, decided: date, notes: dict[int, str]) -> ItemAnswer | str:
    """The item's answer, or the kind of item that is not one."""
    nphies = _outcome(item.get("extension")) or _outcome(response.get("extension"))
    amounts: dict[str, float] = {}
    quantity, reasons = None, []
    for adj in item.get("adjudication") or []:
        category = _code(adj.get("category"))
        if category == "approved-quantity":
            quantity = float(adj.get("value") or 0.0)
        elif category and isinstance(adj.get("amount"), dict):
            amounts[category] = amounts.get(category, 0.0) + float(adj["amount"].get("value") or 0.0)
        reason = _code(adj.get("reason"))
        if reason and reason not in reasons:
            reasons.append(reason)
    if nphies is None:  # no outcome stated: read it from the money
        nphies = "rejected" if amounts.get("benefit", amounts.get("eligible", 0.0)) == 0 and reasons else "approved"
    if nphies in NOT_ANSWERS or nphies not in OUTCOMES:
        return nphies or "unknown_outcome"
    approved = amounts.get("eligible")
    if approved is None:
        approved = amounts.get("benefit", 0.0) + amounts.get("copay", 0.0) + amounts.get("patientShare", 0.0)
    remark = " ".join(notes[n] for n in item.get("noteNumber") or [] if n in notes) or None
    return ItemAnswer(claim_ref, int(item["itemSequence"]), OUTCOMES[nphies], 0.0 if nphies == "rejected" else approved,
                      quantity, reasons, remark, decided, str(response.get("id") or ""),
                      None if nphies == "rejected" else amounts.get("benefit"))


def read_messages(content: bytes) -> Messages:
    """The answers and information requests in a file of NPHIES messages."""
    out = Messages()
    for doc in _documents(content):
        for res in _resources(doc):
            kind = res.get("resourceType")
            if kind == "ClaimResponse":
                if res.get("use") != "claim":
                    out.skip(f"{res.get('use') or 'unknown'}_response")
                    continue
                claim_ref = _identifier(res.get("request"))
                decided = _day(res.get("created"))
                if not claim_ref or decided is None:
                    out.skip("response_without_claim_or_date")
                    continue
                notes = {int(n["number"]): str(n.get("text") or "").strip() for n in res.get("processNote") or []
                         if isinstance(n, dict) and n.get("number") is not None}
                items = [i for i in res.get("item") or [] if isinstance(i, dict)]
                pointed = {n for i in items for n in i.get("noteNumber") or []}
                general = " ".join(t for n, t in notes.items() if n not in pointed and t) or None  # the whole response's
                for item in items:
                    if item.get("itemSequence") is None:
                        out.skip("item_without_sequence")
                        continue
                    answer = _item_answer(res, item, claim_ref, decided, notes)
                    if isinstance(answer, ItemAnswer):
                        if answer.remark is None and answer.outcome != "approved" and not item.get("noteNumber"):
                            answer.remark = general
                        out.answers.append(answer)
                    else:
                        out.skip(f"{answer}_item")
            elif kind == "CommunicationRequest":
                about = next((a for a in res.get("about") or [] if a.get("type") in (None, "Claim")), None)
                text = " ".join(str(p.get("contentString")).strip() for p in res.get("payload") or []
                                if isinstance(p, dict) and p.get("contentString"))
                claim_ref = _identifier(about)
                if not claim_ref or not text:
                    out.skip("request_without_claim_or_text")
                    continue
                ident = next((str(i.get("value")) for i in res.get("identifier") or [] if i.get("value")), res.get("id") or "")
                out.requests.append(InfoRequest(claim_ref, text, _day(res.get("authoredOn")), str(ident)))
            elif kind not in ("MessageHeader", "Patient", "Coverage", "Organization", "Practitioner", "Location",
                              "Encounter", "Claim", "Task", "OperationOutcome"):
                out.skip(str(kind).lower() if kind else "unknown")
    return out


def import_messages(sessions: sessionmaker[Session], tenant_id: str, user: str, content: bytes,
                    scope: frozenset[int] | None = None) -> dict:
    """Store the answers on the claims on file (a new round for an item already answered differently) and the payers'
    requests for information on the items they hold up. Returns what was stored and what was not, with examples."""
    messages = read_messages(content)
    refs = sorted({a.claim_ref for a in messages.answers} | {r.claim_ref for r in messages.requests})
    stored = duplicates = requests_stored = 0
    unknown: list[str] = []
    with sessions() as db:
        _guard_upload(db, tenant_id)  # real answers never go into a synthetic world
        query = select(Claim).where(Claim.tenant_id == tenant_id, Claim.claim_ref.in_(refs))
        if scope is not None:
            query = query.where(branches.clause(Claim.site_id, scope))
        claims = {c.claim_ref: c for c in db.scalars(query)}
        unknown = [r for r in refs if r not in claims]
        items = {(c.claim_ref, i.seq): dict(i.details or {}) for c in claims.values()
                 for i in db.scalars(select(ClaimItem).where(ClaimItem.claim_id == c.id))}
        decisions: dict[tuple[str, int], list[ClaimDecision]] = {}
        for c in claims.values():
            for d in db.scalars(select(ClaimDecision).where(ClaimDecision.claim_id == c.id).order_by(ClaimDecision.round)):
                decisions.setdefault((c.claim_ref, d.item_seq), []).append(d)
        for a in messages.answers:
            claim = claims.get(a.claim_ref)
            if claim is None:
                continue
            if (a.claim_ref, a.item_seq) not in items:
                messages.skip("item_not_on_the_claim")
                continue
            done = decisions.setdefault((a.claim_ref, a.item_seq), [])
            kept = items[(a.claim_ref, a.item_seq)]  # the item's money split, when its sheet had one
            approved = a.approved_amount
            if a.benefit is not None and money.payer_only(kept.get("amount_basis"), kept.get("patient_share")):
                approved = a.benefit  # the item's amount leaves out the patient's share: so must the approved one
            if any(d.decided_on == a.decided_on and d.outcome == a.outcome and abs(d.approved_amount - approved) < 0.005
                   and list(d.reason_codes or []) == a.reason_codes for d in done):
                duplicates += 1
                continue
            row = ClaimDecision(claim_id=claim.id, round=(done[-1].round + 1) if done else 1, item_seq=a.item_seq,
                                outcome=a.outcome, approved_qty=a.approved_qty, approved_amount=approved,
                                reason_codes=a.reason_codes, remark=a.remark, decided_on=a.decided_on)
            db.add(row)
            done.append(row)
            stored += 1
        for r in messages.requests:
            claim = claims.get(r.claim_ref)
            if claim is None:
                continue
            held = [ds[-1] for (ref, _seq), ds in decisions.items() if ref == r.claim_ref and ds and ds[-1].outcome != "approved"]
            for d in held:
                if r.text not in (d.info_request or ""):
                    d.info_request = r.text if not d.info_request else f"{d.info_request} {r.text}"
            requests_stored += bool(held)
            if not held:
                messages.skip("request_without_open_item")
        db.add(AuditLog(tenant_id=tenant_id, user_id=user, action="nphies_imported", object_type="claims",
                        object_id=f"{stored} answers"))
        db.commit()
    return {"answers": stored, "already_stored": duplicates, "information_requests": requests_stored,
            "claims_not_on_file": len(unknown), "examples_not_on_file": unknown[:MAX_EXAMPLES],
            "not_answers": dict(sorted(messages.skipped.items()))}
