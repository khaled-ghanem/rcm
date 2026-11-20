"""The agent's tools: tenant-scoped reads of the claims data, the knowledge base and the shared regulations.

Every fact comes back as `Evidence` with a stable id (`rcm.world.evidence`), a one-line summary the letters may quote, and
the structured values the playbooks reason with. The tools never guess: a contract, a price or a setting that is not on
file returns None, and the agent must say so. Every call is counted and traced for the audit trail.

The tools read the same tables whether the tenant is a sandbox (synthetic world) or a real hospital (uploads and, later,
claims adapters).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from rcm.admin import branches
from rcm.claims import mapping
from rcm.db.models import Tenant
from rcm.db.world_models import (
    ApprovalLink,
    Claim,
    ClaimDecision,
    ClaimDocument,
    ClaimItem,
    Contract,
    ContractClause,
    ContractPrice,
    Member,
    PayerSetting,
    PriorAuthorization,
    RecoveryResolution,
    RegulationSection,
)
from rcm.recovery_agent.deadlines import DeadlineWindows, Window
from rcm.world import evidence as ev
from rcm.world.kb import plain_arabic

WORD = re.compile(r"[A-Za-z؀-ۿ0-9]{3,}")
NEAR_DAYS = 2  # an approval issued this many days after the service may still be that visit's (a person confirms it)


def _usable(row: PriorAuthorization) -> bool:
    """Whether an approval row can cover a service: approved or partial with a quantity. The status is read again,
    not trusted as stored, so a row loaded before statuses were normalized ("Rejected", "مرفوض") is judged the same."""
    return mapping.approval_status(row.status, row.requested_qty, row.approved_qty) in mapping.APPROVAL_USABLE


@dataclass
class Evidence:
    id: str
    kind: str
    summary: str
    data: dict = field(default_factory=dict)


@dataclass
class ItemView:
    seq: int
    service_code: str
    service_name: str
    service_category: str
    quantity: float
    unit_price: float
    amount: float
    decisions: list[dict]  # every round, oldest first: {round, outcome, approved_qty, approved_amount, reason_codes, remark, info_request, decided_on}
    sbs_code: str | None = None  # the standard code sent to NPHIES, when the hospital's data has it
    details: dict = field(default_factory=dict)  # admission / discharge dates, days supply, tooth (the sheet's own)

    @property
    def last(self) -> dict:
        return self.decisions[-1]

    @property
    def paid(self) -> float:
        return float(self.last["approved_amount"]) if self.decisions else 0.0

    @property
    def cut(self) -> bool:
        return bool(self.decisions) and self.last["outcome"] != "approved"


@dataclass
class DocView:
    doc_ref: str
    doc_type: str
    title: str
    attached: bool
    sections: list[dict]  # {"ref", "heading", "text"}


@dataclass
class CaseView:
    claim_ref: str
    payer: str
    member_key: str
    encounter_type: str
    department: str
    service_date: date
    submitted_on: date
    diagnoses: list[str]
    pa_refs: list[str]
    attachments: list[str]
    items: list[ItemView]
    documents: list[DocView]
    evidence: Evidence  # the claim header itself
    # the hospital's own numbers and the visit's people ({"mrn", "visit", "doctor", "sex", "age"}), decrypted: for the
    # treating doctor's card and the records pull list only, never in a letter
    identifiers: dict = field(default_factory=dict)
    # False when the sheet gave no submission date and `submitted_on` only stands in for it: nothing is said about
    # when the claim was filed
    submission_known: bool = True

    def item(self, seq: int) -> ItemView:
        return next(i for i in self.items if i.seq == seq)

    @property
    def decided_on(self) -> date:
        return max(d["decided_on"] for i in self.items for d in i.decisions)

    @property
    def paid_items(self) -> list[int]:
        """Items the payer paid something on in its latest answer. Such a claim is never cancelled: NPHIES reverses the
        adjudication of a cancelled claim, paid items included (IG cancel use case); the unpaid items are answered by a
        Communication per item (NPHIES re-submission guide, partial approval)."""
        return [i.seq for i in self.items if i.decisions and i.paid > 0]


class Toolbox:
    def __init__(self, sessions: sessionmaker[Session], tenant_id: str) -> None:
        self.sessions, self.tenant = sessions, tenant_id
        self.calls: Counter = Counter()
        self.trace: list[dict] = []

    def _log(self, tool: str, ids: list[str]) -> None:
        self.calls[tool] += 1
        self.trace.append({"tool": tool, "evidence": ids[:20]})

    # ---- the claim -------------------------------------------------------------------------------------------------
    def get_case(self, claim_ref: str) -> CaseView:
        with self.sessions() as db:
            claim = db.scalar(select(Claim).where(Claim.tenant_id == self.tenant, Claim.claim_ref == claim_ref))
            if claim is None:
                raise LookupError(claim_ref)
            items = db.scalars(select(ClaimItem).where(ClaimItem.claim_id == claim.id).order_by(ClaimItem.seq)).all()
            decisions = db.scalars(select(ClaimDecision).where(ClaimDecision.claim_id == claim.id)
                                   .order_by(ClaimDecision.round, ClaimDecision.item_seq)).all()
            docs = db.scalars(select(ClaimDocument).where(ClaimDocument.claim_id == claim.id).order_by(ClaimDocument.id)).all()
            by_item: dict[int, list[dict]] = {}
            for d in decisions:
                by_item.setdefault(d.item_seq, []).append({
                    "round": d.round, "outcome": d.outcome, "approved_qty": d.approved_qty, "approved_amount": d.approved_amount,
                    "reason_codes": list(d.reason_codes or []), "remark": d.remark, "info_request": d.info_request,
                    "decided_on": d.decided_on, "received_on": d.received_on})
            view = CaseView(
                claim_ref=claim.claim_ref, payer=claim.payer, member_key=claim.member_key, encounter_type=claim.encounter_type,
                department=claim.department or "", service_date=claim.service_date, submitted_on=claim.submitted_on,
                diagnoses=list(claim.diagnoses or []), pa_refs=list(claim.pa_refs or []), attachments=list(claim.attachments or []),
                items=[ItemView(i.seq, i.service_code, i.service_name or "", i.service_category or "", i.quantity, i.unit_price,
                                i.amount, by_item.get(i.seq, []), i.sbs_code, dict(i.details or {})) for i in items],
                documents=[DocView(d.doc_ref, d.doc_type, d.title, d.doc_ref in (claim.attachments or []), list(d.sections or []))
                           for d in docs],
                evidence=Evidence(ev.claim_id(claim.claim_ref), "claim",
                                  f"Claim {claim.claim_ref}: service on {claim.service_date}, "
                                  + (f"submitted on {claim.submitted_on}, " if claim.submission_known is not False
                                     else "submission date not on file, ")
                                  + f"approval references {', '.join(claim.pa_refs or []) or 'none'}.",
                                  {"service_date": claim.service_date, "submitted_on": claim.submitted_on,
                                   "pa_refs": list(claim.pa_refs or []), "lag_days": (claim.submitted_on - claim.service_date).days}),
                identifiers=dict(claim.identifiers or {}),
                submission_known=claim.submission_known is not False,
            )
        self._log("get_case", [view.evidence.id])
        return view

    # ---- approvals -----------------------------------------------------------------------------------------------
    def find_approvals(self, member_key: str, payer: str, service_code: str, on: date,
                       line: tuple[str, int] | None = None) -> list[Evidence]:
        """Approvals of this member and service, newest first, each saying whether it covers the date. `near_date`:
        issued within NEAR_DAYS after the service (an emergency visit approved after midnight, an admission approved
        the next morning): a candidate a person confirms for the line (`line` = claim and item), never linked by the
        agent alone; once confirmed it counts as valid on the date (`confirmed`). A rejected or pending request is no
        approval and is not returned: it covers nothing, on any date."""
        with self.sessions() as db:
            rows = [r for r in db.scalars(select(PriorAuthorization).where(
                PriorAuthorization.tenant_id == self.tenant, PriorAuthorization.member_key == member_key,
                PriorAuthorization.payer == payer, PriorAuthorization.service_code == service_code)
                .order_by(PriorAuthorization.decided_on.desc())) if _usable(r)]
            confirmed = set() if line is None else set(db.scalars(select(ApprovalLink.pa_ref).where(
                ApprovalLink.tenant_id == self.tenant, ApprovalLink.claim_ref == line[0], ApprovalLink.item_seq == line[1])))
            out = []
            for r in rows:
                near = on < r.decided_on <= on + timedelta(days=NEAR_DAYS) and r.valid_until >= r.decided_on
                linked = r.pa_ref in confirmed and near
                out.append(Evidence(
                    ev.pa_id(r.pa_ref, r.service_code), "approval",
                    f"Approval {r.pa_ref} for {r.service_code}: {r.approved_qty:g} of {r.requested_qty:g} approved on "
                    f"{r.decided_on}, valid until {r.valid_until}"
                    + (", confirmed by the hospital as this visit's approval." if linked else "."),
                    {"pa_ref": r.pa_ref, "service_code": r.service_code, "status": r.status, "approved_qty": r.approved_qty,
                     "requested_qty": r.requested_qty, "decided_on": r.decided_on, "valid_until": r.valid_until,
                     "valid_on_date": r.decided_on <= on <= r.valid_until or linked, "before_date": r.decided_on <= on,
                     "near_date": near and not linked, "confirmed": linked}))
        self._log("find_approvals", [e.id for e in out])
        return out

    def recovery_setting(self, key: str, default: float) -> float:
        """The organization's own recovery setting (docs/services/recovery.md: e.g. the MN floor), else the default."""
        with self.sessions() as db:
            tenant = db.get(Tenant, self.tenant)
            value = (((tenant.config_json or {}).get("recovery") or {}) if tenant is not None else {}).get(key)
        return float(value) if value is not None else default

    def member_approvals(self, member_key: str, payer: str, on: date) -> list[str]:
        """The services this member's approvals with this payer cover on the date (any service): to say that an
        approval exists but for another service (BE-1-5, claim information inconsistent with the approval)."""
        with self.sessions() as db:
            rows = db.scalars(select(PriorAuthorization).where(
                PriorAuthorization.tenant_id == self.tenant, PriorAuthorization.member_key == member_key,
                PriorAuthorization.payer == payer, PriorAuthorization.decided_on <= on, PriorAuthorization.valid_until >= on))
            out = sorted({r.service_code for r in rows if _usable(r)})
        self._log("member_approvals", [])
        return out

    def approval_used(self, member_key: str, payer: str, pa_ref: str, service_code: str, exclude: str) -> float:
        """Quantity of this approved service already billed on other claims that reference the approval: an approval
        belongs to its encounter, and what another claim used cannot be used again."""
        with self.sessions() as db:
            rows = db.execute(select(Claim, ClaimItem).join(ClaimItem, ClaimItem.claim_id == Claim.id).where(
                Claim.tenant_id == self.tenant, Claim.member_key == member_key, Claim.payer == payer,
                Claim.claim_ref != exclude, ClaimItem.service_code == service_code)).all()
            used = sum(i.quantity for c, i in rows if pa_ref in (c.pa_refs or []))
        self._log("approval_used", [])
        return float(used)

    # ---- contract ------------------------------------------------------------------------------------------------
    def _contract(self, db: Session, payer: str, on: date) -> Contract | None:
        return db.scalar(select(Contract).where(
            Contract.tenant_id == self.tenant, Contract.payer == payer, Contract.effective_from <= on,
            or_(Contract.effective_to.is_(None), Contract.effective_to >= on)).order_by(Contract.effective_from.desc()).limit(1))

    def contract_reference(self, payer: str, on: date) -> str | None:
        with self.sessions() as db:
            contract = self._contract(db, payer, on)
            ref = contract.reference if contract else None
        self._log("contract_reference", [ref] if ref else [])
        return ref

    def contract_price(self, payer: str, service_code: str, on: date) -> Evidence | None:
        with self.sessions() as db:
            contract = self._contract(db, payer, on)
            row = None if contract is None else db.scalar(select(ContractPrice).where(
                ContractPrice.contract_id == contract.id, ContractPrice.service_code == service_code,
                ContractPrice.effective_from <= on, or_(ContractPrice.effective_to.is_(None), ContractPrice.effective_to >= on))
                .order_by(ContractPrice.effective_from.desc()).limit(1))
            out = None if row is None or contract is None else Evidence(
                ev.price_id(contract.reference, row.service_code, row.effective_from), "price",
                f"Contract {contract.reference}: {row.service_code} is priced SAR {row.price:.2f} from {row.effective_from}"
                + (f" to {row.effective_to}." if row.effective_to else "."),
                {"contract": contract.reference, "service_code": row.service_code, "price": row.price,
                 "effective_from": row.effective_from,
                 "effective_to": row.effective_to, "contract_start": contract.effective_from})
        self._log("contract_price", [out.id] if out else [])
        return out

    def clauses(self, payer: str, on: date, topics: tuple[str, ...] = ()) -> list[Evidence]:
        with self.sessions() as db:
            contract = self._contract(db, payer, on)
            if contract is None:
                self._log("clauses", [])
                return []
            query = select(ContractClause).where(ContractClause.contract_id == contract.id)
            if topics:
                query = query.where(ContractClause.topic.in_(topics))
            rows = db.scalars(query.order_by(ContractClause.id)).all()
            out = [self._clause_evidence(contract, c) for c in rows]
        self._log("clauses", [e.id for e in out])
        return out

    @staticmethod
    def _clause_evidence(contract: Contract, c: ContractClause) -> Evidence:
        return Evidence(ev.clause_id(contract.reference, c.ref), "clause",
                        f"Clause {c.ref} ({c.title}) of contract {contract.reference}: {c.text_en}",
                        {"ref": c.ref, "topic": c.topic, "title": c.title, "text_en": c.text_en, "text_ar": c.text_ar,
                         "meaning": dict(c.meaning or {}), "contract": contract.reference})

    def search_clauses(self, payer: str, on: date, query: str, limit: int = 3) -> list[Evidence]:
        found = _rank(self.clauses(payer, on), query, lambda e: f"{e.data['title']} {e.data['text_en']} {e.data['text_ar'] or ''}")
        return found[:limit]

    def payer_setting(self, payer: str, key: str) -> Evidence | None:
        with self.sessions() as db:
            row = db.scalar(select(PayerSetting).where(PayerSetting.tenant_id == self.tenant, PayerSetting.payer == payer))
            value = None if row is None else (row.settings or {}).get(key)
        out = None if value is None else Evidence(ev.payer_setting_id(payer, key), "setting",
                                                   f"{payer} {key.replace('_', ' ')}: {value}.",
                                                   {"value": value, "payer": payer, "key": key})
        self._log("payer_setting", [out.id] if out else [])
        return out

    def resubmission_windows(self) -> DeadlineWindows:
        """Resolve a target and its evidence once for the whole worklist."""
        with self.sessions() as db:
            settings = {}
            for row in db.scalars(select(PayerSetting).where(PayerSetting.tenant_id == self.tenant)):
                saved = row.settings or {}
                value = saved.get("resubmission_window_days")
                if value and int(value) > 0:
                    ref = str(saved.get("resubmission_window_source") or "")
                    settings[row.payer] = Window(int(value), "payer_setting", ref or "Institution payer settings",
                                                 bool(ref), row.origin == "synthetic")
            contracts = db.scalars(select(Contract).where(Contract.tenant_id == self.tenant)
                                   .order_by(Contract.effective_from.desc())).all()
            by_id = {c.id: c for c in contracts}
            clauses = {}
            for clause in db.scalars(select(ContractClause).where(
                    ContractClause.contract_id.in_(by_id), ContractClause.topic == "resubmission")
                    .order_by(ContractClause.id)):
                value = (clause.meaning or {}).get("resubmission_window_days")
                if value and int(value) > 0 and clause.contract_id not in clauses:
                    contract = by_id[clause.contract_id]
                    clauses[contract.id] = Window(int(value), "contract", f"{contract.reference} / {clause.ref}",
                                                  True, contract.origin == "synthetic")
            rows = [(c.id, c.payer, c.effective_from, c.effective_to) for c in contracts]
        self._log("resubmission_windows", [])
        return DeadlineWindows(settings, rows, clauses)

    # ---- member ----------------------------------------------------------------------------------------------------
    def policy(self, member_key: str, payer: str) -> Evidence | None:
        with self.sessions() as db:
            row = db.scalar(select(Member).where(Member.tenant_id == self.tenant, Member.member_key == member_key,
                                                 Member.payer == payer))
            out = None if row is None else Evidence(
                ev.policy_id(member_key, payer), "policy",
                f"Coverage with {payer} from {row.policy_start} to {row.policy_end} (class {row.policy_class or 'n/a'}).",
                {"start": row.policy_start, "end": row.policy_end, "class": row.policy_class})
        self._log("policy", [out.id] if out else [])
        return out

    # ---- history ---------------------------------------------------------------------------------------------------
    def claim_history(self, member_key: str, payer: str, service_code: str, exclude: str | None = None) -> list[Evidence]:
        """Earlier and later claims of this member with the same service and their latest adjudication."""
        with self.sessions() as db:
            rows = [(c, i) for c, i in db.execute(
                select(Claim, ClaimItem).join(ClaimItem, ClaimItem.claim_id == Claim.id).where(
                    Claim.tenant_id == self.tenant, Claim.member_key == member_key, Claim.payer == payer,
                    ClaimItem.service_code == service_code)).all() if c.claim_ref != exclude]
            # the latest answer of every line in one read per 500 claims (a frequent patient has a long history)
            latest: dict[tuple[int, int], ClaimDecision] = {}
            ids = sorted({c.id for c, _i in rows})
            for start in range(0, len(ids), 500):
                for d in db.scalars(select(ClaimDecision).where(ClaimDecision.claim_id.in_(ids[start:start + 500]))
                                    .order_by(ClaimDecision.round)):
                    latest[(d.claim_id, d.item_seq)] = d
            out = [self._item_evidence(db, c, i, latest.get((c.id, i.seq), False)) for c, i in rows]
        self._log("claim_history", [e.id for e in out])
        return sorted(out, key=lambda e: e.data["service_date"])

    def paid_items(self, payer: str, service_code: str, since: date | None = None, unit_price: float | None = None,
                   exclude: str | None = None, limit: int = 3) -> list[Evidence]:
        """Items currently accepted in full (any member), newest first. This does not prove cash collection."""
        with self.sessions() as db:
            latest = (select(func.max(ClaimDecision.round)).where(ClaimDecision.claim_id == Claim.id,
                       ClaimDecision.item_seq == ClaimItem.seq).correlate(Claim, ClaimItem).scalar_subquery())
            query = (select(Claim, ClaimItem).join(ClaimItem, ClaimItem.claim_id == Claim.id)
                     .join(ClaimDecision, (ClaimDecision.claim_id == Claim.id) & (ClaimDecision.item_seq == ClaimItem.seq))
                     .where(Claim.tenant_id == self.tenant, Claim.payer == payer, ClaimItem.service_code == service_code,
                            ClaimDecision.outcome == "approved", ClaimDecision.round == latest))
            if since is not None:
                query = query.where(Claim.service_date >= since)
            rows = db.execute(query.order_by(Claim.service_date.desc()).limit(200)).all()
            out = []
            for c, i in rows:
                if c.claim_ref == exclude or (unit_price is not None and abs(i.unit_price - unit_price) > 0.005):
                    continue
                out.append(self._item_evidence(db, c, i))
                if len(out) >= limit:
                    break
        self._log("paid_items", [e.id for e in out])
        return out

    def item_evidence(self, claim_ref: str, seq: int) -> Evidence | None:
        with self.sessions() as db:
            row = db.execute(select(Claim, ClaimItem).join(ClaimItem, ClaimItem.claim_id == Claim.id).where(
                Claim.tenant_id == self.tenant, Claim.claim_ref == claim_ref, ClaimItem.seq == seq)).first()
            out = None if row is None else self._item_evidence(db, row[0], row[1])
        self._log("item_evidence", [out.id] if out else [])
        return out

    def service_stats(self, payer: str, service_code: str, exclude: str | None = None) -> dict:
        """Latest adjudications of other service lines, without counting superseded approvals as current coverage."""
        with self.sessions() as db:
            latest = (select(func.max(ClaimDecision.round)).where(ClaimDecision.claim_id == Claim.id,
                       ClaimDecision.item_seq == ClaimItem.seq).correlate(Claim, ClaimItem).scalar_subquery())
            query = (select(ClaimDecision.outcome, ClaimDecision.reason_codes)
                     .join(Claim, Claim.id == ClaimDecision.claim_id)
                     .join(ClaimItem, (ClaimItem.claim_id == Claim.id) & (ClaimItem.seq == ClaimDecision.item_seq))
                     .where(Claim.tenant_id == self.tenant, Claim.payer == payer, ClaimItem.service_code == service_code,
                            ClaimDecision.round == latest))
            if exclude is not None:
                query = query.where(Claim.claim_ref != exclude)
            rows = db.execute(query).all()
        stats = {"paid": sum(o == "approved" for o, _ in rows),
                 "not_covered": sum(o != "approved" and "CV-1-4" in (codes or []) for o, codes in rows), "decided": len(rows)}
        self._log("service_stats", [])
        return stats

    @staticmethod
    def _item_evidence(db: Session, claim: Claim, item: ClaimItem,
                       known: ClaimDecision | Literal[False] | None = None) -> Evidence:
        """`known`: the line's latest answer when the caller already read it (False: it has none); None: read it."""
        decision: ClaimDecision | None
        if known is None:
            decision = db.scalar(select(ClaimDecision).where(ClaimDecision.claim_id == claim.id,
                                                             ClaimDecision.item_seq == item.seq)
                                 .order_by(ClaimDecision.round.desc()).limit(1))
        else:
            decision = known or None
        outcome = decision.outcome if decision else "pending"
        paid = decision.approved_amount if decision else 0.0
        return Evidence(ev.item_id(claim.claim_ref, item.seq), "item",
                        f"Claim {claim.claim_ref} item {item.seq}: {item.service_code} {item.service_name or ''} on "
                        f"{claim.service_date}, billed SAR {item.amount:.2f} (unit SAR {item.unit_price:.2f}), {outcome}"
                        f"{f' SAR {paid:.2f}' if decision else ''}.",
                        {"claim_ref": claim.claim_ref, "seq": item.seq, "service_code": item.service_code,
                         "service_date": claim.service_date, "unit_price": item.unit_price, "amount": item.amount, "outcome": outcome, "paid": paid,
                         "department": claim.department})

    # ---- documents -------------------------------------------------------------------------------------------------
    def section(self, doc: DocView, section_ref: str) -> Evidence:
        sec = next(s for s in doc.sections if s["ref"] == section_ref)
        out = Evidence(ev.doc_id(doc.doc_ref, section_ref), "document", f"{doc.title} {doc.doc_ref}, {sec['heading']}: {sec['text']}",
                       {"doc_ref": doc.doc_ref, "doc_type": doc.doc_type, "section": section_ref, "text": sec["text"]})
        self._log("read_section", [out.id])
        return out

    def document(self, doc: DocView) -> Evidence:
        out = Evidence(ev.doc_id(doc.doc_ref), "document", f"{doc.title} {doc.doc_ref}.",
                       {"doc_ref": doc.doc_ref, "doc_type": doc.doc_type, "text": " ".join(s["text"] for s in doc.sections)})
        self._log("read_document", [out.id])
        return out

    def other_claim_documents(self, claim_ref: str) -> list[DocView]:
        with self.sessions() as db:
            claim = db.scalar(select(Claim).where(Claim.tenant_id == self.tenant, Claim.claim_ref == claim_ref))
            docs = [] if claim is None else db.scalars(select(ClaimDocument).where(ClaimDocument.claim_id == claim.id)).all()
            attached = set(claim.attachments or []) if claim is not None else set()
            out = [DocView(d.doc_ref, d.doc_type, d.title, d.doc_ref in attached, list(d.sections or [])) for d in docs]
        self._log("other_claim_documents", [ev.doc_id(d.doc_ref) for d in out])
        return out

    def resolution(self, claim_ref: str, seq: int) -> dict | None:
        """The latest reading of a paper a person uploaded for this item (stage 2 of the two-stage intake,
        rcm.recovery_agent.triage): {sufficient, doc_ref, doc_type, quotes: [{section, quote}]}, or None."""
        with self.sessions() as db:
            row = db.scalar(select(RecoveryResolution).where(
                RecoveryResolution.tenant_id == self.tenant, RecoveryResolution.claim_ref == claim_ref,
                RecoveryResolution.item_seq == seq).order_by(RecoveryResolution.id.desc()).limit(1))
            doc_ref = row.doc_ref if row is not None else None
            out = None if row is None else {
                "sufficient": row.sufficient, "doc_ref": doc_ref, "doc_type": row.doc_type,
                "quotes": [{"section": q["section"], "quote": q["quote"]} for q in (row.body or {}).get("found", [])]}
        self._log("resolution", [ev.doc_id(doc_ref)] if doc_ref else [])
        return out

    # ---- regulations -----------------------------------------------------------------------------------------------
    def regulation(self, source: str, ref: str) -> Evidence | None:
        with self.sessions() as db:
            row = db.scalar(select(RegulationSection).where(
                or_(RegulationSection.tenant_id.is_(None), RegulationSection.tenant_id == self.tenant),
                RegulationSection.source == source, RegulationSection.ref == ref))
            out = None if row is None else Evidence(ev.reg_id(row.source, row.ref), "regulation", f"{row.title}: {row.text}",
                                                     {"source": row.source, "ref": row.ref, "title": row.title,
                                                      "text": row.text, "text_ar": row.text_ar, "url": row.url})
        self._log("regulation", [out.id] if out else [])
        return out

    def search_regulations(self, query: str, limit: int = 3) -> list[Evidence]:
        with self.sessions() as db:
            rows = db.scalars(select(RegulationSection).where(
                or_(RegulationSection.tenant_id.is_(None), RegulationSection.tenant_id == self.tenant))).all()
            found = [Evidence(ev.reg_id(r.source, r.ref), "regulation", f"{r.title}: {r.text}",
                              {"source": r.source, "ref": r.ref, "title": r.title, "text": r.text, "text_ar": r.text_ar})
                     for r in rows]
        out = _rank(found, query, lambda e: f"{e.data['title']} {e.data['text']} {e.data['text_ar'] or ''}")[:limit]
        self._log("search_regulations", [e.id for e in out])
        return out

    def denial_patterns(self, sites: frozenset[int] | None = None) -> dict[tuple[str, str], float]:
        """Money at stake per (payer, reason code) over the tenant's cut items (or some branches'): what one bulk
        dispute could cover."""
        with self.sessions() as db:
            rows = db.execute(select(Claim.payer, ClaimDecision.reason_codes, ClaimItem.amount, ClaimDecision.approved_amount)
                              .join(Claim, Claim.id == ClaimDecision.claim_id)
                              .join(ClaimItem, (ClaimItem.claim_id == Claim.id) & (ClaimItem.seq == ClaimDecision.item_seq))
                              .where(Claim.tenant_id == self.tenant, ClaimDecision.outcome != "approved",
                                     *([branches.clause(Claim.site_id, sites)] if sites is not None else []))).all()
        out: dict[tuple[str, str], float] = {}
        for payer, codes, amount, approved in rows:
            if codes:
                key = (payer, codes[0])
                out[key] = out.get(key, 0.0) + float(amount) - float(approved or 0.0)
        self._log("denial_patterns", [])
        return out

    def usage(self) -> dict:
        return {"tool_calls": sum(self.calls.values()), "by_tool": dict(self.calls)}


def _words(text: str) -> set[str]:
    return {w.lower() for w in WORD.findall(plain_arabic(text or ""))}


def _rank(items: list[Evidence], query: str, text) -> list[Evidence]:
    terms = _words(query)
    scored = [(len(terms & _words(text(e))), e) for e in items]
    return [e for score, e in sorted(scored, key=lambda x: -x[0]) if score > 0]
