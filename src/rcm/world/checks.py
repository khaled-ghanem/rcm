"""Consistency checks of a synthetic world: the answer key must be true of the world it describes.

`check_world` returns one line per problem (empty = consistent). It checks the structure (one decision per item,
unique references), that every evidence id resolves to something the tools will be able to read, that evidence marked
"on file" uses only knowledge the tenant has, and, per mechanism, that the facts behind the label hold (an approval
valid on the date, the price on the date, the window, the twin claim, the document sections). A world that fails any
check is never written.
"""

from __future__ import annotations

from collections import Counter
from datetime import timedelta

from rcm.world import evidence as ev
from rcm.world.contracts import CONTRACT_PREFIX
from rcm.world.mechanisms import (
    FACT_EMERGENCY,
    FACT_NECESSITY,
    FACT_NEW_CONDITION,
    MECHANISMS,
    ROUTES,
    SENDING_ROUTES,
)
from rcm.world.official import official_sections
from rcm.world.synthetic import World, WorldClaim, _required_documents

CHECKS = (
    "structure", "evidence resolves", "evidence on file", "synthetic contracts", "mechanism facts", "clean items",
    "amounts", "deadlines",
)


def check_world(world: World) -> list[str]:
    world.reindex()
    problems: list[str] = []
    problems += _structure(world)
    problems += _contracts(world)
    resolver = EvidenceResolver(world)
    for case in world.cases:
        claim = world.claim(case["claim_ref"])
        for issue in case["issues"]:
            where = f"{case['case_id']} item {issue['item_seq']} ({issue['mechanism']})"
            for group in issue["evidence_sets"]:
                for eid in group["ids"]:
                    if not resolver.exists(eid):
                        problems.append(f"{where}: evidence {eid} does not resolve")
                if group["on_file"] and not all(resolver.on_file(eid) for eid in group["ids"]):
                    problems.append(f"{where}: an on-file evidence set uses knowledge that is not on file")
            for eid in issue["basis"]:
                if not resolver.exists(eid):
                    problems.append(f"{where}: basis {eid} does not resolve")
            problems += [f"{where}: {p}" for p in _mechanism_facts(world, claim, issue)]
            problems += [f"{where}: {p}" for p in _amounts_and_deadline(issue)]
    problems += _clean_items(world)
    return problems


def _structure(world: World) -> list[str]:
    out: list[str] = []
    refs = Counter(c.claim_ref for c in world.claims)
    out += [f"claim {r} appears {n} times" for r, n in refs.items() if n > 1]
    docs = Counter(d.doc_ref for c in world.claims for d in c.documents)
    out += [f"document {r} appears {n} times" for r, n in docs.items() if n > 1]
    pas = Counter((p.pa_ref, p.service_code) for p in world.pas)
    out += [f"approval {r} appears {n} times" for r, n in pas.items() if n > 1]
    for claim in world.claims:
        seqs = [i.seq for i in claim.items]
        if not seqs or sorted(seqs) != sorted({d.item_seq for d in claim.decisions}) or len(claim.decisions) != len(seqs):
            out.append(f"claim {claim.claim_ref}: decisions do not match its items")
        if claim.document("clinical_note") is None:
            out.append(f"claim {claim.claim_ref}: no clinical note")
        if not set(claim.attachments) <= {d.doc_ref for d in claim.documents}:
            out.append(f"claim {claim.claim_ref}: an attachment is not one of its documents")
        if (claim.member_key, claim.payer) not in world._members:
            out.append(f"claim {claim.claim_ref}: unknown member")
    for case in world.cases:
        if case["split"] not in ("dev", "test", "sealed"):
            out.append(f"{case['case_id']}: bad split")
        for issue in case["issues"]:
            if issue["route"] not in ROUTES or issue["mechanism"] not in MECHANISMS:
                out.append(f"{case['case_id']}: unknown route or mechanism")
    return out


def _contracts(world: World) -> list[str]:
    out = []
    for payer, contract in world.contracts.items():
        if not contract.reference.startswith(CONTRACT_PREFIX) or "synthetic" not in contract.clause("1.1").text_en:
            out.append(f"contract of {payer} is not marked synthetic")
        if not contract.prices:
            out.append(f"contract of {payer} has no prices")
    return out


class EvidenceResolver:
    """Does an evidence id point at something in the world, and could the tenant's tools read it (knowledge on file)?"""

    def __init__(self, world: World) -> None:
        self.world = world
        self.contracts = {c.reference: c for c in world.contracts.values()}
        self.on_file_refs = {world.contracts[p].reference for p in world.contracts_on_file}
        self.settings_slugs = {ev.slug(p) for p in world.settings_on_file}
        self.payer_slugs = {ev.slug(p) for p in world.payers}
        self.docs = {d.doc_ref: d for c in world.claims for d in c.documents}
        self.pas = {(p.pa_ref, p.service_code) for p in world.pas}
        self.hidden_pas = {tuple(h) for h in world.hidden_pas}
        self.members = {(m.member_key, ev.slug(m.payer)) for m in world.members}
        self.regs = {(s["source"], s["ref"]) for s in official_sections()}

    def exists(self, eid: str) -> bool:
        try:
            ref = ev.parse(eid)
        except ValueError:
            return False
        p = ref.parts
        if ref.kind == "pa":
            return (p[0], p[1]) in self.pas
        if ref.kind == "clause":
            contract = self.contracts.get(p[0])
            return contract is not None and any(c.ref == p[1] for c in contract.clauses)
        if ref.kind == "price":
            contract = self.contracts.get(p[0])
            return contract is not None and any(r.effective_from.isoformat() == p[2] for r in contract.price_rows(p[1]))
        if ref.kind == "payer":
            return p[0] in self.payer_slugs and p[1] in ("filing_window_days", "resubmission_window_days",
                                                         "dispute_window_days", "pa_threshold_sar")
        if ref.kind == "policy":
            return (p[0], p[1]) in self.members
        if ref.kind == "claim":
            return p[0] in self.world._claims
        if ref.kind == "item":
            claim = self.world._claims.get(p[0])
            return claim is not None and any(i.seq == int(p[1]) for i in claim.items)
        if ref.kind == "doc":
            doc = self.docs.get(p[0])
            return doc is not None and (len(p) == 1 or any(s["ref"] == p[1] for s in doc.sections))
        if ref.kind == "reg":
            return (p[0], p[1]) in self.regs
        return False

    def on_file(self, eid: str) -> bool:
        if not self.exists(eid):
            return False
        ref = ev.parse(eid)
        if ref.kind in ("clause", "price"):
            return ref.parts[0] in self.on_file_refs
        if ref.kind == "payer":
            return ref.parts[0] in self.settings_slugs
        if ref.kind == "pa":
            return (ref.parts[0], ref.parts[1]) not in self.hidden_pas
        return True


def _mechanism_facts(world: World, claim: WorldClaim, issue: dict) -> list[str]:
    mech = issue["mechanism"]
    item = claim.item(issue["item_seq"])
    decision = claim.decision(item.seq)
    contract = world.contracts[claim.payer]
    member = world.member(claim.member_key, claim.payer)
    approvals = [p for p in world.approvals(claim.member_key, item.service_code) if p.pa_ref == claim.approval_ref]
    valid = [p for p in approvals if p.decided_on <= claim.service_date <= p.valid_until]
    linked = [p for p in valid if p.pa_ref in claim.pa_refs]
    price = contract.price_on(item.service_code, claim.service_date)
    window = contract.terms["filing_window_days"]
    twins = [c for c in world.claims if c.companion_of == claim.claim_ref and c.items[0].service_code == item.service_code]
    twin = twins[0] if twins else None
    fact = f"{FACT_NECESSITY}:{item.service_code}"
    documented = any(d.sections_with(fact) for d in claim.documents)
    note = claim.document("clinical_note")
    required = _required_documents(claim, contract).get(item.pa_category or "", [])
    triage = claim.document("triage_note")
    rules = {
        "pa_unlinked": not claim.pa_refs and any(p.approved_qty >= item.quantity for p in valid),
        "pa_overlooked": any(p.approved_qty >= item.quantity for p in linked),
        "pa_absent": not approvals,
        "pa_expired": bool(approvals) and not valid,
        "pa_quantity_exceeded": bool(approvals) and all(p.approved_qty < item.quantity for p in approvals)
        and abs(decision.approved_amount - round(item.unit_price * (item.approved_qty or 0), 2)) < 0.01,
        "emergency_exempt": claim.encounter_type == "emergency" and triage is not None
        and bool(triage.sections_with(FACT_EMERGENCY)),
        "price_above_contract": price is not None and item.unit_price > price.price
        and abs(decision.approved_amount - round(price.price * item.quantity, 2)) < 0.01,
        "outdated_price_applied": contract.amended(item.service_code) and claim.service_date >= contract.amendment_date
        and price is not None and item.unit_price == price.price and decision.approved_amount < item.amount,
        "member_not_covered": not member.covers(claim.service_date),
        "coverage_wrongly_denied": member.covers(claim.service_date),
        "service_excluded": item.service_code in contract.terms["exclusions"],
        "exclusion_misapplied": item.service_code not in contract.terms["exclusions"],
        "late_submission": (claim.submitted_on - claim.service_date).days > window,
        "timely_filing_misjudged": (claim.submitted_on - claim.service_date).days <= window,
        "true_duplicate": twin is not None and twin.service_date == claim.service_date
        and twin.member_key == claim.member_key and twin.decision(1).outcome == "approved",
        "false_duplicate": twin is not None and twin.service_date != claim.service_date
        and twin.decision(1).outcome == "approved",
        "followup_same_condition": twin is not None and twin.complaint == claim.complaint
        and timedelta(0) < claim.service_date - twin.service_date < timedelta(days=contract.terms["followup_days"])
        and note is not None and not note.sections_with(FACT_NEW_CONDITION),
        "followup_new_condition": twin is not None and twin.complaint != claim.complaint
        and timedelta(0) < claim.service_date - twin.service_date < timedelta(days=contract.terms["followup_days"])
        and note is not None and bool(note.sections_with(FACT_NEW_CONDITION)),
        "document_not_attached": any(
            (d := claim.document(t)) is not None and d.doc_ref not in claim.attachments for t in required),
        "document_absent": any(claim.document(t) is None or (t == "clinical_note" and note is not None and not
                                                             note.sections_with("document:clinical_note")) for t in required),
        "necessity_documented": documented,
        "necessity_undocumented": not documented,
    }
    return [] if rules[mech] else ["the world does not show what the mechanism says"]


def _amounts_and_deadline(issue: dict) -> list[str]:
    out = []
    if issue["at_stake"] < 0 or issue["recoverable_amount"] > issue["at_stake"] + 0.005:
        out.append("amounts out of order")
    if (issue["deadline"] is not None) != (issue["route"] in SENDING_ROUTES):
        out.append("a deadline belongs to sending routes only")
    if issue["recoverable"] and not issue["evidence_sets"]:
        out.append("recoverable without evidence")
    return out


def _clean_items(world: World) -> list[str]:
    """Items nothing was injected into are billed at the contract price and paid in full (defects the payer missed
    are paid as billed, so they are left out)."""
    out = []
    missed = {(u["claim_ref"], u["item_seq"]) for u in world.undetected}
    for claim in world.claims:
        if claim.claim_mechanism or (claim.claim_ref, None) in missed:
            continue
        contract = world.contracts[claim.payer]
        for item in claim.items:
            if item.mechanism is not None or (claim.claim_ref, item.seq) in missed:
                continue
            price = contract.price_on(item.service_code, claim.service_date)
            decision = claim.decision(item.seq)
            if price is None or abs(item.unit_price - price.price) > 0.005 or decision.outcome != "approved" \
                    or abs(decision.approved_amount - item.amount) > 0.005:
                out.append(f"claim {claim.claim_ref} item {item.seq}: a clean item is not billed and paid at the contract price")
    return out
