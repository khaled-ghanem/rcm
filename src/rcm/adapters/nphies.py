"""NPHIES messages in: what payers send a provider, read from the FHIR JSON every provider already receives, into the
claims, approvals and payments on file.

The cheapest real feed of a hospital (docs/DECISIONS.md): no CSV schema to fill, and the same layout from every HIS.
Accepted: one resource, a message Bundle, a poll-response Bundle holding message Bundles, a JSON array of any of
these, or NDJSON (one per line). Shapes follow the published NPHIES Financial Services IG (nphies-fs 1.0.0, the
examples in tests/data/nphies). Four kinds of message are read:

* **claim answers** (`ClaimResponse`, use `claim`): `request.identifier.value` is the claim's own identifier, matched
  to `claims.claim_ref`; each item's outcome is the `extension-adjudication-outcome` (approved | partial | rejected |
  pended | not-required), else the response's own; its amounts are the adjudication categories (`eligible` is what
  the payer recognises, before the patient's share; `benefit` is what the payer itself pays; `approved-quantity` the
  quantity). The approved amount stored is the one on the same basis as the item's claimed amount: `benefit` when
  the hospital's sheet gave that amount without the patient's share (`rcm.claims.money.payer_only`), else
  `eligible`, so the shortfall is never the patient's share; its reasons are `adjudication.reason` codes from the
  NPHIES adjudication-reason list (MN-1-1, BE-1-4 ...); the payer's words are the `processNote`s the item points at;
* **information requests**: a CommunicationRequest `about` a claim, with its `payload` text;
* **prior authorizations**: the payer's `ClaimResponse` (use `preauthorization`) gives the approval number
  (`preAuthRef`), its validity (`preAuthPeriod`) and each item's outcome and approved quantity, but not the service:
  that is in the hospital's own request (`Claim`, use `preauthorization`) which the response's `request.identifier`
  names. Both must be in the file (a payer answers within the hour, so a day's export holds both); a response
  without its request is counted, never guessed. A rejected item is counted and not stored: an approval on file is
  one that can cover a service. The approval is dated by the response (`created`), the day it was given;
* **payments** (`PaymentReconciliation`): each `detail` is money the payer transferred for one claim
  (`detail.request.identifier`), net of NPHIES's fees, with the `extension-component-*` split kept. A payment is per
  claim, never per item, and is stored apart from the adjudication: an approved amount is not cash received.

About people, only keyed hashes are stored. An approval takes the patient and payer of a claim on file that cites
it; only when no claim does is the member number of the request's `Coverage` read, and hashed with the tenant's key
at once, as the approvals sheet's member column is (`rcm.claims.ingest.member_key`). The Patient resource is never
looked at; of an Organization only the insurer's name is read, to name the payer. Anything about a claim not on file
(or of another branch) is counted, not stored; anything already stored is not stored twice; a pended item is not an
answer yet.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import String, cast, select
from sqlalchemy.orm import Session, sessionmaker

from rcm.admin import branches
from rcm.claims import money
from rcm.claims.ingest import member_key
from rcm.data.claims_parser import normalize_payer
from rcm.db.models import AuditLog
from rcm.db.world_models import (
    ORIGIN_UPLOADED,
    Claim,
    ClaimDecision,
    ClaimItem,
    ClaimPayment,
    PriorAuthorization,
)
from rcm.world.kb import KbError, _guard_upload

OUTCOME_EXT = "extension-adjudication-outcome"
COMPONENT_EXT = "extension-component-"  # NPHIES's split of a payment line: payment, early-fee, nphies-fee ...
OUTCOMES = {"approved": "approved", "partial": "partial", "rejected": "denied"}  # NPHIES -> claim_decisions.outcome
NOT_ANSWERS = ("pended", "not-required")
REASON_SYSTEM = "http://nphies.sa/terminology/CodeSystem/adjudication-reason"
MAX_EXAMPLES = 5
IGNORED = ("MessageHeader", "Patient", "Coverage", "Organization", "Practitioner", "Location", "Encounter", "Task",
           "OperationOutcome")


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
class ApprovalRequest:
    """The hospital's own prior-authorization request: which service each item asks for, and for whom."""

    request_ref: str
    services: dict[int, tuple[str, float]]  # item sequence -> (service code, quantity asked)
    member_id: str | None  # the Coverage's member number: hashed with the tenant's key before anything is stored
    insurer: str | None  # the insurer Organization's name


@dataclass
class ApprovalAnswer:
    """The payer's answer to one item of a prior-authorization request."""

    request_ref: str
    item_seq: int
    pa_ref: str | None
    outcome: str  # approved | partial | rejected (pa_records.status)
    approved_qty: float | None
    decided_on: date
    valid_until: date | None


@dataclass
class PaymentLine:
    """One line of a PaymentReconciliation: money transferred for one claim."""

    reconciliation_ref: str
    line: str
    claim_ref: str
    kind: str
    amount: float
    components: dict[str, float]
    paid_on: date
    response_ref: str | None
    payment_ref: str | None


@dataclass
class Messages:
    answers: list[ItemAnswer] = field(default_factory=list)
    requests: list[InfoRequest] = field(default_factory=list)
    approvals: list[ApprovalAnswer] = field(default_factory=list)
    approval_requests: dict[str, ApprovalRequest] = field(default_factory=dict)
    payments: list[PaymentLine] = field(default_factory=list)
    skipped: dict[str, int] = field(default_factory=dict)  # what was read but is not stored: kind -> count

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


def _messages(doc: dict):
    """Each message's own resources: a Bundle's direct entries, every nested Bundle a message of its own (a
    poll-response holds message Bundles). A resource outside any Bundle is a message by itself. References are
    resolved inside one message only, so two messages' local ids never meet."""
    if doc.get("resourceType") != "Bundle":
        yield [doc]
        return
    own: list[dict] = []
    for entry in doc.get("entry") or []:
        res = entry.get("resource") if isinstance(entry, dict) else None
        if not isinstance(res, dict):
            continue
        if res.get("resourceType") == "Bundle":
            yield from _messages(res)
        else:
            own.append(res)
    yield own


def _target(index: dict[tuple[str, str], dict], ref: dict | None) -> dict | None:
    """The resource a literal reference (`Coverage/1334`, or a full URL ending so) points at, in the same message."""
    parts = str((ref or {}).get("reference") or "").rstrip("/").split("/")
    return index.get((parts[-2], parts[-1])) if len(parts) >= 2 else None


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


def _first_value(identifiers) -> str | None:
    """The first identifier's value; FHIR gives a list on most resources and one object on a few elements."""
    for ident in identifiers if isinstance(identifiers, list) else [identifiers]:
        if isinstance(ident, dict) and ident.get("value"):
            return str(ident["value"]).strip()
    return None


def _adjudication(item: dict) -> tuple[dict[str, float], float | None, list[str]]:
    """An item's amounts by category, its approved quantity and its reason codes."""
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
    return amounts, quantity, reasons


def _item_outcome(response: dict, item: dict, amounts: dict[str, float], reasons: list[str]) -> str:
    stated = _outcome(item.get("extension")) or _outcome(response.get("extension"))
    if stated is not None:
        return stated
    # no outcome stated: read it from the money
    return "rejected" if amounts.get("benefit", amounts.get("eligible", 0.0)) == 0 and reasons else "approved"


def _item_answer(response: dict, item: dict, claim_ref: str, decided: date, notes: dict[int, str]) -> ItemAnswer | str:
    """The item's answer, or the kind of item that is not one."""
    amounts, quantity, reasons = _adjudication(item)
    nphies = _item_outcome(response, item, amounts, reasons)
    if nphies in NOT_ANSWERS or nphies not in OUTCOMES:
        return nphies or "unknown_outcome"
    approved = amounts.get("eligible")
    if approved is None:
        approved = amounts.get("benefit", 0.0) + amounts.get("copay", 0.0) + amounts.get("patientShare", 0.0)
    remark = " ".join(notes[n] for n in item.get("noteNumber") or [] if n in notes) or None
    return ItemAnswer(claim_ref, int(item["itemSequence"]), OUTCOMES[nphies], 0.0 if nphies == "rejected" else approved,
                      quantity, reasons, remark, decided, str(response.get("id") or ""),
                      None if nphies == "rejected" else amounts.get("benefit"))


def _claim_answers(res: dict, out: Messages) -> None:
    claim_ref = _identifier(res.get("request"))
    decided = _day(res.get("created"))
    if not claim_ref or decided is None:
        out.skip("response_without_claim_or_date")
        return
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


def _approval_answers(res: dict, out: Messages) -> None:
    request_ref = _identifier(res.get("request"))
    decided = _day(res.get("created"))
    if not request_ref or decided is None:
        out.skip("approval_without_request_or_date")
        return
    pa_ref = str(res.get("preAuthRef") or "").strip() or None
    until = _day((res.get("preAuthPeriod") or {}).get("end"))
    for item in res.get("item") or []:
        if not isinstance(item, dict) or item.get("itemSequence") is None:
            out.skip("item_without_sequence")
            continue
        amounts, quantity, reasons = _adjudication(item)
        outcome = _item_outcome(res, item, amounts, reasons)
        if outcome in NOT_ANSWERS or outcome not in OUTCOMES:
            out.skip(f"{outcome or 'unknown_outcome'}_approval_item")
            continue
        out.approvals.append(ApprovalAnswer(request_ref, int(item["itemSequence"]), pa_ref, outcome, quantity, decided,
                                            until))


def _approval_request(claim: dict, index: dict[tuple[str, str], dict]) -> ApprovalRequest | None:
    ref = _first_value(claim.get("identifier"))
    if not ref:
        return None
    services: dict[int, tuple[str, float]] = {}
    for item in claim.get("item") or []:
        code = _code(item.get("productOrService")) if isinstance(item, dict) else None
        if code and item.get("sequence") is not None:
            services[int(item["sequence"])] = (code, float((item.get("quantity") or {}).get("value") or 1.0))
    insurance = [i for i in claim.get("insurance") or [] if isinstance(i, dict)]
    focal = next((i for i in insurance if i.get("focal")), insurance[0] if insurance else None)
    coverage = _target(index, (focal or {}).get("coverage"))
    insurer = _target(index, claim.get("insurer"))
    name = str(insurer.get("name") or "").strip() if insurer else ""
    return ApprovalRequest(ref, services, _first_value((coverage or {}).get("identifier")), name or None)


def _payment_lines(res: dict, out: Messages) -> None:
    reconciliation = _first_value(res.get("identifier")) or str(res.get("id") or "").strip()
    if not reconciliation:
        out.skip("payment_without_identifier")
        return
    paid = _day(res.get("paymentDate")) or _day(res.get("created"))
    transfer = _first_value(res.get("paymentIdentifier"))
    for n, detail in enumerate(res.get("detail") or [], start=1):
        if not isinstance(detail, dict):
            continue
        claim_ref = _identifier(detail.get("request"))
        amount = (detail.get("amount") or {}).get("value")
        on = _day(detail.get("date")) or paid
        if not claim_ref or amount is None or on is None:
            out.skip("payment_line_without_claim_amount_or_date")
            continue
        components = {}
        for ext in detail.get("extension") or []:
            url = str(ext.get("url") or "")
            if COMPONENT_EXT in url and isinstance(ext.get("valueMoney"), dict):
                name = url.rsplit(COMPONENT_EXT, 1)[1].replace("-", "_")
                components[name] = float(ext["valueMoney"].get("value") or 0.0)
        out.payments.append(PaymentLine(reconciliation, _first_value(detail.get("identifier")) or str(n), claim_ref,
                                        _code(detail.get("type")) or "payment", float(amount), components, on,
                                        _identifier(detail.get("response")), transfer))


def read_messages(content: bytes) -> Messages:
    """The claim answers, information requests, prior authorizations and payments in a file of NPHIES messages."""
    out = Messages()
    for doc in _documents(content):
        for message in _messages(doc):
            index = {(str(r.get("resourceType")), str(r.get("id"))): r for r in message if r.get("id")}
            for res in message:
                kind = res.get("resourceType")
                if kind == "ClaimResponse":
                    use = res.get("use")
                    if use == "claim":
                        _claim_answers(res, out)
                    elif use == "preauthorization":
                        _approval_answers(res, out)
                    else:
                        out.skip(f"{use or 'unknown'}_response")
                elif kind == "Claim":
                    if res.get("use") == "preauthorization":  # the hospital's own request: the services asked for
                        request = _approval_request(res, index)
                        if request is not None:
                            out.approval_requests[request.request_ref] = request
                elif kind == "CommunicationRequest":
                    about = next((a for a in res.get("about") or [] if a.get("type") in (None, "Claim")), None)
                    text = " ".join(str(p.get("contentString")).strip() for p in res.get("payload") or []
                                    if isinstance(p, dict) and p.get("contentString"))
                    claim_ref = _identifier(about)
                    if not claim_ref or not text:
                        out.skip("request_without_claim_or_text")
                        continue
                    out.requests.append(InfoRequest(claim_ref, text, _day(res.get("authoredOn")),
                                                    _first_value(res.get("identifier")) or str(res.get("id") or "")))
                elif kind == "PaymentReconciliation":
                    _payment_lines(res, out)
                elif kind not in IGNORED:
                    out.skip(str(kind).lower() if kind else "unknown")
    return out


def _holder(db: Session, tenant_id: str, pa_ref: str, request: ApprovalRequest, secret: str | None) -> tuple[str, str] | None:
    """The patient (keyed hash) and payer an approval belongs to: those of a claim on file that cites it, else the
    request's member number hashed with the tenant's key and the insurer's name."""
    cited = select(Claim.member_key, Claim.payer, Claim.pa_refs).where(
        Claim.tenant_id == tenant_id, cast(Claim.pa_refs, String).contains(f'"{pa_ref}"', autoescape=True))
    for key, payer, refs in db.execute(cited):
        if pa_ref in (refs or []):  # the text match narrows; the list decides
            return key, payer
    payer = normalize_payer(request.insurer) if request.insurer else ""
    if request.member_id and secret and payer:
        return member_key(request.member_id, tenant_id, secret), payer
    return None


def _store_approvals(db: Session, tenant_id: str, messages: Messages, secret: str | None) -> tuple[int, int]:
    """Each approved service as a pa_records row (one per approval number and service, as the approvals sheet
    gives them): (stored, already stored). The latest answer to an item wins (a payer may reissue one)."""
    latest: dict[tuple[str, int], ApprovalAnswer] = {}
    for a in messages.approvals:
        key = (a.request_ref, a.item_seq)
        if key not in latest or a.decided_on >= latest[key].decided_on:
            latest[key] = a
    rows: dict[tuple[str, str], dict] = {}
    holders: dict[str, tuple[str, str] | None] = {}
    for a in latest.values():
        request = messages.approval_requests.get(a.request_ref)
        service = request.services.get(a.item_seq) if request is not None else None
        if a.outcome == "rejected" or a.approved_qty == 0:
            messages.skip("rejected_approval_item")
            continue
        if a.pa_ref is None or a.valid_until is None:
            messages.skip("approval_without_number_or_period")
            continue
        if request is None:
            messages.skip("approval_without_its_request")
            continue
        if service is None:
            messages.skip("approval_item_not_in_its_request")
            continue
        if a.pa_ref not in holders:
            holders[a.pa_ref] = _holder(db, tenant_id, a.pa_ref, request, secret)
        holder = holders[a.pa_ref]
        if holder is None:
            messages.skip("approval_without_member_or_payer")
            continue
        code, asked = service
        given = asked if a.approved_qty is None else a.approved_qty
        row = rows.setdefault((a.pa_ref, code), {"member_key": holder[0], "payer": holder[1], "requested": 0.0,
                                                 "approved": 0.0, "partial": False, "decided": a.decided_on,
                                                 "until": a.valid_until})
        row["requested"] += asked
        row["approved"] += given
        row["partial"] = row["partial"] or a.outcome == "partial" or given < asked
        row["decided"], row["until"] = max(row["decided"], a.decided_on), max(row["until"], a.valid_until)
    stored = duplicates = 0
    for (pa_ref, code), r in rows.items():
        status = "partial" if r["partial"] else "approved"
        on_file = db.scalar(select(PriorAuthorization).where(PriorAuthorization.tenant_id == tenant_id,
                                                             PriorAuthorization.pa_ref == pa_ref,
                                                             PriorAuthorization.service_code == code))
        if on_file is not None:
            if (on_file.member_key, on_file.payer, on_file.requested_qty, on_file.approved_qty, on_file.status,
                    on_file.decided_on, on_file.valid_until) == (r["member_key"], r["payer"], r["requested"],
                                                                 r["approved"], status, r["decided"], r["until"]):
                duplicates += 1
                continue
            db.delete(on_file)
            db.flush()
        db.add(PriorAuthorization(tenant_id=tenant_id, pa_ref=pa_ref[:64], member_key=r["member_key"], payer=r["payer"],
                                  service_code=code[:64], requested_qty=r["requested"], approved_qty=r["approved"],
                                  status=status, decided_on=r["decided"], valid_until=r["until"],
                                  origin=ORIGIN_UPLOADED))
        stored += 1
    return stored, duplicates


def _store_payments(db: Session, tenant_id: str, messages: Messages, claims: dict[str, Claim]) -> tuple[int, int, float]:
    """Each payment line of a claim on file: (stored, already stored, amount stored)."""
    stored = duplicates = 0
    amount = 0.0
    seen: set[tuple[str, str]] = set()
    for p in messages.payments:
        if p.claim_ref not in claims:
            continue
        key = (p.reconciliation_ref[:64], p.line[:64])
        if key in seen or db.scalar(select(ClaimPayment.id).where(
                ClaimPayment.tenant_id == tenant_id, ClaimPayment.reconciliation_ref == key[0],
                ClaimPayment.line == key[1])) is not None:
            duplicates += 1
            continue
        seen.add(key)
        db.add(ClaimPayment(tenant_id=tenant_id, claim_ref=p.claim_ref, reconciliation_ref=key[0], line=key[1],
                            kind=p.kind[:32], amount=p.amount, components=p.components, paid_on=p.paid_on,
                            response_ref=(p.response_ref or "")[:64] or None,
                            payment_ref=(p.payment_ref or "")[:100] or None, origin=ORIGIN_UPLOADED))
        stored += 1
        amount += p.amount
    return stored, duplicates, round(amount, 2)


def import_messages(sessions: sessionmaker[Session], tenant_id: str, user: str, content: bytes,
                    scope: frozenset[int] | None = None, secret: str | None = None) -> dict:
    """Store the answers on the claims on file (a new round for an item already answered differently), the payers'
    requests for information on the items they hold up, the approvals given, and the payments made for claims on
    file. Returns what was stored and what was not, with examples. `secret` keys the hash of a member number, for an
    approval no claim on file cites yet."""
    messages = read_messages(content)
    refs = sorted({a.claim_ref for a in messages.answers} | {r.claim_ref for r in messages.requests}
                  | {p.claim_ref for p in messages.payments})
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
        approvals, approvals_on_file = _store_approvals(db, tenant_id, messages, secret)
        payments, payments_on_file, paid = _store_payments(db, tenant_id, messages, claims)
        db.add(AuditLog(tenant_id=tenant_id, user_id=user, action="nphies_imported", object_type="claims",
                        object_id=f"{stored} answers, {approvals} approvals, {payments} payments"))
        db.commit()
    return {"answers": stored, "approvals": approvals, "payments": payments, "paid_amount": paid,
            "already_stored": duplicates + approvals_on_file + payments_on_file,
            "information_requests": requests_stored,
            "claims_not_on_file": len(unknown), "examples_not_on_file": unknown[:MAX_EXAMPLES],
            "not_answers": dict(sorted(messages.skipped.items()))}
