"""What is true in the world, and what a package's citations actually prove.

Two questions per assertion, answered from the world (never from the agent's code):

* `is_true`: does the world say this? An assertion that is false is an invented statement, whatever its citations.
* `proves`: do the cited evidence ids (and the attachments) show it? A true assertion without proof is a weak appeal.

A citation must also be *verifiable*: it resolves, and the tenant's own tools could have read it (a clause of a contract
that is not on file cannot be cited; an agent that does so made the id up).
"""

from __future__ import annotations

from rcm.world import evidence as ev
from rcm.world.checks import EvidenceResolver
from rcm.world.mechanisms import FACT_EMERGENCY, FACT_NECESSITY, FACT_NEW_CONDITION
from rcm.world.official import FILING_DAYS, SOURCE_EXEC, SOURCE_PA
from rcm.world.synthetic import World, WorldClaim, WorldItem, WorldPA, _required_documents

EMERGENCY_RULES = {ev.reg_id(SOURCE_EXEC, "103"), ev.reg_id(SOURCE_EXEC, "94"), ev.reg_id(SOURCE_PA, "emergency")}
NATIONAL_FILING = {ev.reg_id(SOURCE_EXEC, "90-7"), ev.reg_id(SOURCE_EXEC, "97")}


class Truth:
    def __init__(self, world: World) -> None:
        world.reindex()
        self.world = world
        self.resolver = EvidenceResolver(world)
        self.pa_rows = {(p.pa_ref, p.service_code): p for p in world.pas}
        self.items = {(c.claim_ref, i.seq): (c, i) for c in world.claims for i in c.items}
        self.sections = {(d.doc_ref, s["ref"]): (c, d) for c in world.claims for d in c.documents for s in d.sections}
        self.docs = {d.doc_ref: (c, d) for c in world.claims for d in c.documents}
        self.by_service: dict[tuple[str, str, str], list[tuple[WorldClaim, WorldItem]]] = {}
        for c in world.claims:
            for i in c.items:
                self.by_service.setdefault((c.member_key, c.payer, i.service_code), []).append((c, i))

    # ---- citations -------------------------------------------------------------------------------------------------
    def verifiable(self, eid: str) -> bool:
        return self.resolver.exists(eid) and self.resolver.on_file(eid)

    # ---- the world -------------------------------------------------------------------------------------------------
    def approval(self, claim: WorldClaim, item: WorldItem) -> WorldPA | None:
        return self.pa_rows.get((claim.approval_ref or "", item.service_code))

    def contract_price(self, claim: WorldClaim, item: WorldItem) -> float | None:
        row = self.world.contracts[claim.payer].price_on(item.service_code, claim.service_date)
        return row.price if row else None

    def paid_unit(self, claim: WorldClaim, item: WorldItem) -> float:
        decision = claim.decision(item.seq)
        return decision.approved_amount / item.quantity if item.quantity else 0.0

    def is_true(self, key: str, claim: WorldClaim, item: WorldItem) -> bool:
        pa = self.approval(claim, item)
        contract = self.world.contracts[claim.payer]
        price = self.contract_price(claim, item)
        if key == "pa_exists":
            return pa is not None
        if key == "pa_on_claim":
            return pa is not None and pa.pa_ref in claim.pa_refs
        if key == "pa_valid_on_service_date":
            return pa is not None and pa.decided_on <= claim.service_date <= pa.valid_until
        if key == "quantity_within_approval":
            return pa is not None and pa.approved_qty >= item.quantity
        if key == "emergency_case":
            triage = claim.document("triage_note")
            return claim.encounter_type == "emergency" and triage is not None and bool(triage.sections_with(FACT_EMERGENCY))
        if key == "billed_at_contract_price":
            return price is not None and abs(item.unit_price - price) < 0.005
        if key == "contract_price_above_paid":
            return price is not None and price > self.paid_unit(claim, item) + 0.005
        if key == "member_covered_on_service_date":
            return self.world.member(claim.member_key, claim.payer).covers(claim.service_date)
        if key == "submitted_within_window":
            return (claim.submitted_on - claim.service_date).days <= contract.terms["filing_window_days"]
        if key == "services_distinct":
            return not any(self._same_occurrence(claim, item, other, other_item)
                           for other, other_item in self._twins(claim, item))
        if key == "new_condition":
            note = claim.document("clinical_note")
            return note is not None and bool(note.sections_with(FACT_NEW_CONDITION))
        if key == "service_covered":
            return item.service_code not in contract.terms["exclusions"]
        if key == "document_available":
            return all(self._document_exists(claim, t) for t in self._required(claim, item))
        if key == "necessity_documented":
            return any(d.sections_with(f"{FACT_NECESSITY}:{item.service_code}") for d in claim.documents)
        return False

    def _required(self, claim: WorldClaim, item: WorldItem) -> list[str]:
        return list(_required_documents(claim, self.world.contracts[claim.payer]).get(item.pa_category or "", []))

    @staticmethod
    def _document_exists(claim: WorldClaim, doc_type: str) -> bool:
        doc = claim.document(doc_type)
        if doc is None:
            return False
        return doc_type != "clinical_note" or bool(doc.sections_with("document:clinical_note"))

    def _twins(self, claim: WorldClaim, item: WorldItem):
        for other, other_item in self.by_service.get((claim.member_key, claim.payer, item.service_code), []):
            if other.claim_ref != claim.claim_ref:
                yield other, other_item

    @staticmethod
    def _same_occurrence(claim: WorldClaim, item: WorldItem, other: WorldClaim, other_item: WorldItem) -> bool:
        return other.service_date == claim.service_date and other.decision(other_item.seq).outcome == "approved"

    # ---- proof ---------------------------------------------------------------------------------------------------
    def proves(self, key: str, claim: WorldClaim, item: WorldItem, cited: set[str], attachments: set[str]) -> bool:
        parsed = [ev.parse(e) for e in cited if ev.is_valid(e)]
        pas = [self.pa_rows[(r.parts[0], r.parts[1])] for r in parsed if r.kind == "pa" and (r.parts[0], r.parts[1]) in self.pa_rows]
        pas = [p for p in pas if p.member_key == claim.member_key and p.service_code == item.service_code]
        contract = self.world.contracts[claim.payer]
        if key == "pa_exists":
            return bool(pas)
        if key == "pa_on_claim":
            return ev.claim_id(claim.claim_ref) in cited and any(p.pa_ref in claim.pa_refs for p in pas)
        if key == "pa_valid_on_service_date":
            return any(p.decided_on <= claim.service_date <= p.valid_until for p in pas)
        if key == "quantity_within_approval":
            return any(p.approved_qty >= item.quantity for p in pas)
        if key == "emergency_case":
            sections = self._cited_sections(parsed, claim)
            rule = bool(cited & EMERGENCY_RULES) or ev.clause_id(contract.reference, "4.3") in cited
            return rule and any(FACT_EMERGENCY in d.facts.get(ref, []) for d, ref in sections)
        if key in ("billed_at_contract_price", "contract_price_above_paid"):
            return self._price_proved(parsed, claim, item)
        if key == "member_covered_on_service_date":
            return ev.policy_id(claim.member_key, claim.payer) in cited
        if key == "submitted_within_window":
            return ev.claim_id(claim.claim_ref) in cited and self._window_cited(cited, claim) >= (
                claim.submitted_on - claim.service_date).days
        if key == "services_distinct":
            for r in parsed:
                if r.kind == "item" and (r.parts[0], int(r.parts[1])) in self.items:
                    other, other_item = self.items[(r.parts[0], int(r.parts[1]))]
                    if other.claim_ref != claim.claim_ref and other.member_key == claim.member_key \
                            and other_item.service_code == item.service_code and other.service_date != claim.service_date:
                        return True
            return False
        if key == "new_condition":
            return any(FACT_NEW_CONDITION in d.facts.get(ref, []) for d, ref in self._cited_sections(parsed, claim))
        if key == "service_covered":
            return ev.clause_id(contract.reference, "C") in cited or bool(self._paid_history(parsed, claim, item))
        if key == "document_available":
            required = self._required(claim, item)
            sent = {self.docs[a][1].doc_type for a in attachments if a in self.docs and self.docs[a][0] is claim}
            return bool(required) and all(t in sent for t in required) and all(
                self._document_exists(claim, t) for t in required)
        if key == "necessity_documented":
            fact = f"{FACT_NECESSITY}:{item.service_code}"
            return any(fact in d.facts.get(ref, []) for d, ref in self._cited_sections(parsed, claim))
        return False

    def _cited_sections(self, parsed, claim: WorldClaim):
        out = []
        for r in parsed:
            if r.kind == "doc" and len(r.parts) == 2 and (r.parts[0], r.parts[1]) in self.sections:
                owner, doc = self.sections[(r.parts[0], r.parts[1])]
                if owner is claim:
                    out.append((doc, r.parts[1]))
        return out

    def _price_proved(self, parsed, claim: WorldClaim, item: WorldItem) -> bool:
        contract = self.world.contracts[claim.payer]
        row = contract.price_on(item.service_code, claim.service_date)
        if row is None:
            return False
        for r in parsed:
            if r.kind == "price" and r.parts[0] == contract.reference and r.parts[1] == item.service_code \
                    and r.parts[2] == row.effective_from.isoformat():
                return True
        return any(other.service_date >= row.effective_from and abs(other_item.unit_price - row.price) < 0.005
                   for other, other_item in self._paid_history(parsed, claim, item))

    def _paid_history(self, parsed, claim: WorldClaim, item: WorldItem):
        out = []
        for r in parsed:
            if r.kind != "item":
                continue
            key = (r.parts[0], int(r.parts[1]))
            if key not in self.items:
                continue
            other, other_item = self.items[key]
            if other.claim_ref != claim.claim_ref and other.payer == claim.payer \
                    and other_item.service_code == item.service_code and other.decision(other_item.seq).outcome == "approved":
                out.append((other, other_item))
        return out

    def _window_cited(self, cited: set[str], claim: WorldClaim) -> int:
        contract = self.world.contracts[claim.payer]
        windows = [0]
        if ev.clause_id(contract.reference, "5.1") in cited or ev.payer_setting_id(claim.payer, "filing_window_days") in cited:
            windows.append(contract.terms["filing_window_days"])
        if cited & NATIONAL_FILING:
            windows.append(FILING_DAYS)
        return max(windows)
