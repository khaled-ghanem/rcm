"""The hospital team between rounds: people who do the agent's tasks, honestly.

* authorization staff check the payer portal (`approval_lookup`): an approval that exists only at the payer is recorded
  in the hospital system; when none exists, nothing changes;
* the admin uploads the payer's contract (`upload`): the world's contract becomes "on file";
* the treating clinician answers a documentation task (`document`) for medical necessity with a dated addendum, but only
  when the record already holds the justification (for instance in shorthand the reader could not follow). A record
  with no justification gets nothing: the clinician never writes a reason after the fact that did not exist. Missing
  results or plans (SE) are not produced either.

Changes go to the tenant's database and to the world's truth indexes, so the agent and the simulated payer both see them.
"""

from __future__ import annotations

import zlib

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from rcm.db.world_models import (
    ORIGIN_SYNTHETIC,
    Claim,
    ClaimDocument,
    Contract,
    ContractClause,
    ContractPrice,
    PriorAuthorization,
)
from rcm.recovery_agent.evaluation.truth import Truth
from rcm.recovery_agent.types import Package
from rcm.world.documents import WorldDocument, justification
from rcm.world.mechanisms import FACT_NECESSITY
from rcm.world.synthetic import World, WorldClaim


class StaffSimulator:
    def __init__(self, world: World, sessions: sessionmaker[Session], tenant_id: str, truth: Truth,
                 completion: float = 0.8) -> None:
        self.world, self.sessions, self.tenant, self.truth = world, sessions, tenant_id, truth
        self.completion = completion  # share of tasks people actually get to before the deadline
        self.done: dict[str, int] = {"approval_lookup": 0, "upload": 0, "document": 0, "found": 0, "skipped": 0}

    def complete(self, package: Package) -> bool:
        claim = self.world.claim(package.claim_ref)
        changed = False
        for task in package.tasks:
            kind = task.get("kind")
            if kind not in self.done:
                continue
            draw = zlib.crc32(f"{package.claim_ref}|{package.round}|{kind}|{task.get('item_seq')}".encode()) / 2 ** 32
            if draw >= self.completion:
                self.done["skipped"] += 1
                continue
            self.done[kind] += 1
            if kind == "approval_lookup":
                found = self._reveal_approvals(claim, task.get("item_seq"))
            elif kind == "upload":
                found = self._upload_contract(claim.payer)
            else:
                found = self._addendum(claim, task.get("item_seq"))
            self.done["found"] += found
            changed |= found
        return changed

    def _reveal_approvals(self, claim: WorldClaim, seq: int | None) -> bool:
        codes = {i.service_code for i in claim.items if seq is None or i.seq == seq}
        rows = [p for p in self.world.pas if [p.pa_ref, p.service_code] in self.world.hidden_pas
                and p.member_key == claim.member_key and p.payer == claim.payer and p.service_code in codes]
        if not rows:
            return False
        with self.sessions() as db:
            for p in rows:
                db.add(PriorAuthorization(tenant_id=self.tenant, pa_ref=p.pa_ref, member_key=p.member_key, payer=p.payer,
                                          service_code=p.service_code, requested_qty=p.requested_qty,
                                          approved_qty=p.approved_qty, status=p.status, decided_on=p.decided_on,
                                          valid_until=p.valid_until, origin=ORIGIN_SYNTHETIC, world_id=self.world.world_id))
                self.world.hidden_pas.remove([p.pa_ref, p.service_code])
                self.truth.resolver.hidden_pas.discard((p.pa_ref, p.service_code))
            db.commit()
        return True

    def _upload_contract(self, payer: str) -> bool:
        if payer in self.world.contracts_on_file:
            return False
        contract = self.world.contracts[payer]
        with self.sessions() as db:
            row = Contract(tenant_id=self.tenant, payer=payer, reference=contract.reference, title=contract.title,
                           effective_from=contract.effective_from, effective_to=contract.effective_to, terms=contract.terms,
                           origin=ORIGIN_SYNTHETIC, world_id=self.world.world_id, source_name="uploaded during the run",
                           created_by="staff")
            db.add(row)
            db.flush()
            db.add_all(ContractPrice(contract_id=row.id, service_code=r.service_code, service_name=r.service_name,
                                     price=r.price, effective_from=r.effective_from, effective_to=r.effective_to)
                       for r in contract.prices)
            db.add_all(ContractClause(contract_id=row.id, ref=c.ref, topic=c.topic, title=c.title, text_en=c.text_en,
                                      text_ar=c.text_ar, meaning=c.meaning) for c in contract.clauses)
            db.commit()
        self.world.contracts_on_file.append(payer)
        self.truth.resolver.on_file_refs.add(contract.reference)
        return True

    def _addendum(self, claim: WorldClaim, seq: int | None) -> bool:
        if seq is None:
            return False
        item = claim.item(seq)
        fact = f"{FACT_NECESSITY}:{item.service_code}"
        if not any(d.sections_with(fact) for d in claim.documents):
            return False  # nothing in the record to restate: no addendum
        ref = f"DOC-{claim.claim_ref}-A{sum(d.doc_type == 'addendum' for d in claim.documents) + 1}"
        rng = np.random.default_rng(zlib.crc32(f"{claim.claim_ref}|{seq}".encode()))
        when = max(d.decided_on for d in claim.decisions)
        text = (f"Addendum written on {when} to the visit of {claim.service_date}: " + justification(
            item.kind, item.service_name, claim.diagnoses, rng, claim.service_date, claim.complaint,
            claim.encounter_type == "emergency", item.pa_category == "advanced_imaging"))
        doc = WorldDocument(ref, "addendum", "Clinical addendum", [{"ref": "A1", "heading": "Addendum", "text": text}],
                            {"A1": [fact]})
        with self.sessions() as db:
            claim_id = db.scalar(select(Claim.id).where(Claim.tenant_id == self.tenant, Claim.claim_ref == claim.claim_ref))
            db.add(ClaimDocument(tenant_id=self.tenant, claim_id=claim_id, doc_ref=ref, doc_type="addendum",
                                 title=doc.title, sections=doc.sections, origin=ORIGIN_SYNTHETIC))
            db.commit()
        claim.documents.append(doc)
        self.truth.docs[ref] = (claim, doc)
        self.truth.sections[(ref, "A1")] = (claim, doc)
        self.truth.resolver.docs[ref] = doc
        return True
