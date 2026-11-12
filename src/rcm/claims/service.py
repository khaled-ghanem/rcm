"""Checking a claim before it goes: the scrubber's problems and the decomposed model's risk, item by item.

A stored claim (uploaded, or in a sandbox world) is checked by reference; a claim typed in or sent by another system is
checked from JSON without being stored (`check_payload`), so nothing about the patient stays. Both read the facts
through the recovery agent's tools, so the check and the agent never disagree about what is on file.

The model is optional: without a trained claims model the check returns the scrubber's problems only. Its risks carry
their provenance (synthetic until the heads are retrained on the tenant's own answered claims), and the notes say which
facts could not be checked (no contract on file, unknown filing window, no history), because "nothing found" must never
be read as "nothing wrong".
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from rcm.admin import branches
from rcm.claims.context import HistoryStats, ItemContext, build_context
from rcm.claims.ingest import member_key, sections_of
from rcm.claims.model import PROVENANCE, ClaimsModel, trained_on_real_claims
from rcm.claims.scrubber import HIGH, INFO, MEDIUM, Problem, scrub
from rcm.codes import mapping
from rcm.codes.matcher import default_matcher
from rcm.codes.sbs import EFFECTIVE
from rcm.data.claims_parser import normalize_payer
from rcm.db.models import AuditLog
from rcm.db.world_models import ORIGIN_SYNTHETIC, Claim, ClaimDecision, ClaimDocument, ClaimItem
from rcm.localize.glossary import arabic_name
from rcm.logging import get_logger
from rcm.recovery_agent.tools import CaseView, DocView, Evidence, ItemView, Toolbox
from rcm.world import evidence as ev
from rcm.world.kb import SandboxConflict

log = get_logger(__name__)

SEVERITY_RANK = {HIGH: 0, MEDIUM: 1, INFO: 2}
HEAD_LABELS = {
    "authorization": ("Prior authorization", "الموافقة المسبقة"),
    "billing": ("Billing and price", "الفوترة والسعر"),
    "coverage": ("Coverage", "التغطية"),
    "administrative": ("Administrative", "إجراءات إدارية"),
    "documentation": ("Documentation", "التوثيق"),
    "necessity": ("Medical necessity", "الضرورة الطبية"),
}
FACTS = ("emergency", "pa_category", "pa_needed", "pa_linked", "pa_unlinked", "pa_expired", "pa_qty_short", "price_known",
         "price_ratio", "price_changed", "filing_window", "filing_window_known", "days_left_to_file", "member_covered",
         "excluded", "not_covered_rate", "duplicate_same_day", "repeat_within_days", "followup_within_window",
         "required_docs", "required_docs_missing", "missing_docs", "mn_rate", "justified_in_attachments", "justified_in_record",
         "pa_available", "sbs_code", "sbs_status", "sbs_suggestions", "sbs_best")
NOTES = {
    "no_contract": ("No contract with this payer is on file for the service date: prices, exclusions and required "
                    "documents were not checked.",
                    "لا يوجد عقد مسجل مع شركة التأمين في تاريخ الخدمة: لم يتم فحص الأسعار والاستثناءات والمستندات المطلوبة."),
    "window_assumed": ("The payer's filing window is not on file: the national 30-day limit was used (CHI Executive "
                       "Regulation art. 90-7).",
                       "مدة رفع المطالبات لشركة التأمين غير مسجلة: استُخدم الحد النظامي 30 يومًا (المادة 90-7 من اللائحة التنفيذية)."),
    "pa_unknown": ("Whether some services need an approval is unknown (no national category applies and the payer's "
                   "threshold is not on file).",
                   "لا يُعرف إن كانت بعض الخدمات تتطلب موافقة مسبقة (لا تنطبق فئة وطنية وحد شركة التأمين غير مسجل)."),
    "no_coverage": ("The member's coverage is not on file: eligibility was not checked.",
                    "تغطية المستفيد غير مسجلة: لم يتم فحص الأهلية."),
    "no_history": ("There is no answered claim from this payer yet: the medical-necessity risk was not estimated.",
                   "لا توجد مطالبات مُجاب عليها من شركة التأمين بعد: لم تُقدَّر مخاطر الضرورة الطبية."),
    "sbs_unknown": ("Some services have no SBS code and no confirmed mapping: their standard codes were not checked "
                    "(confirm the mappings under codes).",
                    "بعض الخدمات بلا رمز SBS ولا ربط معتمد: لم تُفحص رموزها المعيارية (اعتمد الربط في قسم الرموز)."),
    "risk_hidden": ("Risk numbers are hidden until the model is trained on this organization's own answered claims; the "
                    "problems above come from the rules, the approvals and the contract.",
                    "أرقام المخاطر مخفية حتى يُدرَّب النموذج على مطالبات منشأتكم المُجاب عليها؛ المشكلات أعلاه من القواعد والموافقات والعقد."),
    "synthetic_model": ("The risk model is trained on the synthetic claims world: read its numbers as indicative until it "
                        "is retrained on this hospital's answered claims.",
                        "نموذج المخاطر مدرَّب على عالم المطالبات الاصطناعي: اعتبر أرقامه استرشادية حتى يُعاد تدريبه على مطالبات المستشفى المُجاب عليها."),
}


class NotFound(LookupError):
    pass


def load_model(registry_dir: Path | None) -> ClaimsModel | None:
    if registry_dir is None or not (Path(registry_dir) / "claims" / "aliases.json").exists():
        return None
    try:
        return ClaimsModel.load(Path(registry_dir))
    except Exception as exc:  # a broken model must not stop the API: the check falls back to the scrubber
        log.error("claims model could not be loaded: %s", type(exc).__name__)
        return None


def case_from_payload(payload: dict, tenant_id: str, secret: str) -> CaseView:
    """A claim sent as JSON, as the tools would read it if it were stored. The member id is hashed the way uploads are,
    so the member's approvals, coverage and earlier claims on file are found; nothing is written."""
    ref = str(payload.get("claim_ref") or "DRAFT").strip()
    service_date: date = payload["service_date"]
    submitted_on: date = payload.get("submitted_on") or date.today()
    items = []
    for n, raw in enumerate(payload["items"], start=1):
        qty = float(raw["quantity"])
        unit = raw.get("unit_price")
        amount = raw.get("amount")
        unit = float(unit) if unit is not None else round(float(amount) / qty, 2)
        amount = float(amount) if amount is not None else round(unit * qty, 2)
        details = {k: raw[k] for k in ("tooth", "surface") if raw.get(k)}  # dental charting, when the system sends it
        items.append(ItemView(int(raw.get("seq") or n), str(raw["service_code"]).strip(), raw.get("service_name") or "",
                              raw.get("service_category") or "", qty, unit, amount, [], raw.get("sbs_code") or None,
                              details))
    docs = [DocView(f"DOC-{ref}-P{n}", d["doc_type"], d.get("title") or d["doc_type"], bool(d.get("attached", True)),
                    sections_of(d["text"])) for n, d in enumerate(payload.get("documents") or [], start=1)]
    pa_refs = [str(p).strip() for p in payload.get("pa_refs") or [] if str(p).strip()]
    return CaseView(
        claim_ref=ref, payer=normalize_payer(payload["payer"]),
        member_key=member_key(payload.get("member_id") or f"draft:{ref}", tenant_id, secret),
        encounter_type=payload.get("encounter_type") or "outpatient", department=payload.get("department") or "",
        service_date=service_date, submitted_on=submitted_on, diagnoses=list(payload.get("diagnoses") or []),
        pa_refs=pa_refs, attachments=[d.doc_ref for d in docs if d.attached], items=items, documents=docs,
        evidence=Evidence(ev.claim_id(ref), "claim", f"Claim {ref} (not stored): service on {service_date}.",
                          {"service_date": service_date, "submitted_on": submitted_on, "pa_refs": pa_refs,
                           "lag_days": (submitted_on - service_date).days}))


class ClaimsService:
    def __init__(self, sessions: sessionmaker[Session], registry_dir: Path | None, secret: str,
                 model: ClaimsModel | None = None, show_risk: bool | None = None) -> None:
        """`show_risk`: whether the risk model's numbers reach the report; by default only once the model has learned
        from real answered claims (a synthetic one would read as a promise)."""
        self.sessions, self.secret = sessions, secret
        self.model = model if model is not None else load_model(registry_dir)
        self.show_risk = trained_on_real_claims() if show_risk is None else show_risk
        self._history: dict[str, tuple[tuple, HistoryStats]] = {}

    # ---- checks ----------------------------------------------------------------------------------------------------
    def check(self, tenant_id: str, claim_ref: str, as_of: date | None = None) -> dict:
        """A stored claim; a draft (no answer yet) is read as of today, an answered one as of its submission."""
        tools = Toolbox(self.sessions, tenant_id)
        try:
            case = tools.get_case(claim_ref)
        except LookupError as exc:
            raise NotFound(claim_ref) from exc
        decided = any(i.decisions for i in case.items)
        return self._report(tools, case, as_of or (case.submitted_on if decided else date.today()), stored=True)

    def check_payload(self, tenant_id: str, payload: dict, as_of: date | None = None) -> dict:
        tools = Toolbox(self.sessions, tenant_id)
        case = case_from_payload(payload, tenant_id, self.secret)
        return self._report(tools, case, as_of or case.submitted_on, stored=False)

    def history(self, tools: Toolbox) -> HistoryStats:
        """The tenant's decision counts, rebuilt only when its decisions change."""
        with self.sessions() as db:
            key = tuple(db.execute(select(func.count(ClaimDecision.id), func.max(ClaimDecision.id))
                                   .join(Claim, Claim.id == ClaimDecision.claim_id)
                                   .where(Claim.tenant_id == tools.tenant)).one())
        cached = self._history.get(tools.tenant)
        if cached is not None and cached[0] == key:
            return cached[1]
        stats = HistoryStats(tools)
        self._history[tools.tenant] = (key, stats)
        return stats

    def _report(self, tools: Toolbox, case: CaseView, as_of: date, stored: bool) -> dict:
        contexts = build_context(tools, case, as_of=as_of, history=self.history(tools),
                                 codes=mapping.confirmed(self.sessions, tools.tenant), matcher=default_matcher())
        contract = tools.contract_reference(case.payer, case.service_date)
        problems = scrub(contexts)
        shown = self.model is not None and self.show_risk
        risks = {r["seq"]: r for r in self.model.predict(contexts)} if shown and self.model else {}
        items = [self._item(c, case.item(c.seq), [p for p in problems if p.seq == c.seq], risks.get(c.seq))
                 for c in contexts]
        counts = {s: sum(p.severity == s for p in problems) for s in (HIGH, MEDIUM, INFO)}
        amounts = {c.seq: c.amount for c in contexts}
        urgent = sorted((p for p in problems if p.severity != INFO), key=lambda p: (SEVERITY_RANK[p.severity], -amounts[p.seq]))
        fix_first = [{"seq": p.seq, "code": p.code, "severity": p.severity, "amount": amounts[p.seq], "text_en": p.text,
                      "text_ar": p.text_ar} for p in urgent]
        return {
            "claim_ref": case.claim_ref, "stored": stored, "payer": case.payer, "payer_ar": arabic_name(case.payer),
            "service_date": case.service_date,
            "encounter_type": case.encounter_type, "as_of": as_of,
            "contract": contract,
            "verdict": "fix" if counts[HIGH] else "review" if counts[MEDIUM] else "ready",
            "summary": {"items": len(items), "billed": round(sum(amounts.values()), 2), "problems": counts,
                        "amount_blocked": round(sum(i["amount"] for i in items if i["blocking"]), 2),
                        "expected_cut": (round(sum(i["amount"] * i["risk"]["p_cut"] for i in items), 2)
                                         if shown else None)},
            "fix_first": fix_first,
            "items": items,
            "notes": self._notes(contract, contexts, case.service_date),
            "model": None if self.model is None else {
                "version": self.model.version, "numbers_shown": shown,
                "heads": {h: {"label_en": en, "label_ar": ar, "provenance": PROVENANCE[h]}
                          for h, (en, ar) in HEAD_LABELS.items()}},
        }

    @staticmethod
    def _item(c: ItemContext, item: ItemView, problems: list[Problem], risk: dict | None) -> dict:
        problems = sorted(problems, key=lambda p: SEVERITY_RANK[p.severity])
        last = item.decisions[-1] if item.decisions else None
        return {
            "seq": c.seq, "service_code": c.service_code, "service_name": item.service_name, "quantity": item.quantity,
            "unit_price": item.unit_price, "amount": c.amount,
            "blocking": any(p.severity == HIGH for p in problems),
            "problems": [{"code": p.code, "severity": p.severity, "text_en": p.text, "text_ar": p.text_ar} for p in problems],
            "risk": None if risk is None else {"p_cut": risk["p_cut"], "reason": risk["reason"], "heads": risk["heads"]},
            "facts": {k: getattr(c, k) for k in FACTS},
            "outcome": None if last is None else {"round": last["round"], "outcome": last["outcome"],
                                                  "approved_amount": last["approved_amount"],
                                                  "reason_codes": last["reason_codes"]},
        }

    def _notes(self, contract: str | None, contexts: list[ItemContext], service_date: date) -> list[dict]:
        keys = []
        if contract is None:
            keys.append("no_contract")
        if contexts and not contexts[0].filing_window_known:
            keys.append("window_assumed")
        if any(c.pa_needed is None for c in contexts):
            keys.append("pa_unknown")
        if any(c.member_covered is None for c in contexts):
            keys.append("no_coverage")
        if any(c.mn_rate is None for c in contexts):
            keys.append("no_history")
        if service_date >= EFFECTIVE and any(c.sbs_code is None for c in contexts):
            keys.append("sbs_unknown")
        if self.model is not None and not self.show_risk:
            keys.append("risk_hidden")
        elif self.model is not None and any(p.startswith("synthetic") for p in PROVENANCE.values()):
            keys.append("synthetic_model")
        return [{"key": k, "text_en": NOTES[k][0], "text_ar": NOTES[k][1]} for k in keys]

    # ---- stored claims ---------------------------------------------------------------------------------------------
    def list_claims(self, tenant_id: str, payer: str | None = None, state: str | None = None, q: str | None = None,
                    limit: int = 100, offset: int = 0, sites: frozenset[int] | None = None) -> dict:
        """Stored claims, newest service first. state: draft (no answer yet) | answered | cut (an item cut in its last
        answer)."""
        with self.sessions() as db:
            answered = select(ClaimDecision.id).where(ClaimDecision.claim_id == Claim.id).exists()
            query = select(Claim).where(Claim.tenant_id == tenant_id)
            if sites is not None:  # a branch's own claims (rcm.admin.branches)
                query = query.where(branches.clause(Claim.site_id, sites))
            if payer:
                query = query.where(Claim.payer == normalize_payer(payer))
            if state == "draft":
                query = query.where(~answered)
            elif state in ("answered", "cut"):
                query = query.where(answered)
            if q:
                query = query.where(Claim.claim_ref.contains(q.strip(), autoescape=True))
            claims = db.scalars(query.order_by(Claim.service_date.desc(), Claim.id.desc())).all()
            in_tenant = Claim.tenant_id == tenant_id  # joined rather than IN (ids): a tenant can hold many claims
            billed: dict[int, list[float]] = {}
            for cid, amount in db.execute(select(ClaimItem.claim_id, ClaimItem.amount)
                                          .join(Claim, Claim.id == ClaimItem.claim_id).where(in_tenant)):
                billed.setdefault(cid, []).append(amount)
            latest: dict[tuple[int, int], ClaimDecision] = {}
            for d in db.scalars(select(ClaimDecision).join(Claim, Claim.id == ClaimDecision.claim_id).where(in_tenant)):
                if (d.claim_id, d.item_seq) not in latest or d.round > latest[(d.claim_id, d.item_seq)].round:
                    latest[(d.claim_id, d.item_seq)] = d
        decisions: dict[int, list[ClaimDecision]] = {}
        for (cid, _seq), d in latest.items():
            decisions.setdefault(cid, []).append(d)
        rows = []
        for c in claims:
            mine = decisions.get(c.id, [])
            cut = [d for d in mine if d.outcome != "approved"]
            if state == "cut" and not cut:
                continue
            rows.append({"claim_ref": c.claim_ref, "payer": c.payer, "payer_ar": arabic_name(c.payer),
                         "encounter_type": c.encounter_type,
                         "service_date": c.service_date, "submitted_on": c.submitted_on if mine else None,
                         "items": len(billed.get(c.id, [])), "billed": round(sum(billed.get(c.id, [])), 2),
                         "state": "draft" if not mine else "cut" if cut else "answered",
                         "paid": round(sum(d.approved_amount for d in mine), 2) if mine else None,
                         "origin": c.origin, "site_id": c.site_id})
        return {"total": len(rows), "claims": rows[offset:offset + limit]}

    def get_claim(self, tenant_id: str, claim_ref: str) -> dict:
        tools = Toolbox(self.sessions, tenant_id)
        try:
            case = tools.get_case(claim_ref)
        except LookupError as exc:
            raise NotFound(claim_ref) from exc
        return {"claim_ref": case.claim_ref, "payer": case.payer, "payer_ar": arabic_name(case.payer),
                "encounter_type": case.encounter_type,
                "department": case.department, "service_date": case.service_date, "submitted_on": case.submitted_on,
                "diagnoses": case.diagnoses, "pa_refs": case.pa_refs,
                "items": [{"seq": i.seq, "service_code": i.service_code, "service_name": i.service_name,
                           "service_category": i.service_category, "quantity": i.quantity, "unit_price": i.unit_price,
                           "amount": i.amount, "decisions": i.decisions} for i in case.items],
                "documents": [{"doc_ref": d.doc_ref, "doc_type": d.doc_type, "title": d.title, "attached": d.attached,
                               "sections": d.sections} for d in case.documents]}

    def delete_claim(self, tenant_id: str, user: str, claim_ref: str) -> list[str]:
        """Remove an uploaded claim with its items, answers and documents (a hospital's right to delete its data).
        A synthetic world's claims stay: the world's answer key depends on them. Returns the documents' refs, whose
        own files the caller removes."""
        with self.sessions() as db:
            claim = db.scalar(select(Claim).where(Claim.tenant_id == tenant_id, Claim.claim_ref == claim_ref))
            if claim is None:
                raise NotFound(claim_ref)
            if claim.origin == ORIGIN_SYNTHETIC:
                raise SandboxConflict("claims of a synthetic world cannot be deleted one by one")
            refs = list(db.scalars(select(ClaimDocument.doc_ref).where(ClaimDocument.claim_id == claim.id)))
            for model in (ClaimDecision, ClaimItem, ClaimDocument):
                db.execute(delete(model).where(model.claim_id == claim.id))
            db.delete(claim)
            db.add(AuditLog(tenant_id=tenant_id, user_id=user, action="claim_deleted", object_type="claim",
                            object_id=claim_ref[:64]))
            db.commit()
        return refs
