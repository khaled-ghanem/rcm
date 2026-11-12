"""Playbooks: what an experienced RCM specialist checks for each denial reason, and what the evidence says to do.

One investigation per reason family, each ending in a `Finding`: the action (appeal on a route, close, clinician task,
obtain knowledge, ask the payer, human review), the assertions with the evidence that proves them, the attachments and
claim corrections, and the agent's confidence. Assertions are built only from tool results, never from the remark or
from a guess: a fact that is not found is not asserted, and a case that cannot be proved is closed or handed to the
person who can fix it.

Order of strength used across playbooks: the tenant's contract or settings, then the national regulation (CHI Executive
Regulation), then the payer's own practice (what it paid on other claims). The last is used only when it is consistent
(at least two payments and no pattern of refusals), so an occasional payer mistake is never presented as a rule.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from rcm.explain.nphies import error_name, is_error_code
from rcm.localize.glossary import document_name
from rcm.recovery_agent import reader
from rcm.recovery_agent.intake import DeniedItem
from rcm.recovery_agent.router import DENTAL, iso, service_kind
from rcm.recovery_agent.tools import CaseView, DocView, Evidence, Toolbox
from rcm.recovery_agent.types import (
    ACTION_APPEAL,
    ACTION_ASK_REASON,
    ACTION_CLINICIAN,
    ACTION_CORRECT,
    ACTION_KNOWLEDGE,
    ACTION_NOT_RECOVERABLE,
    ACTION_REVIEW,
    TASK_EMERGENCY_CARE,
    Assertion,
)
from rcm.world.mechanisms import ROUTE_CORRECTED, ROUTE_DISPUTE, ROUTE_INFORMATION, ROUTE_JUSTIFIED
from rcm.world.official import FILING_DAYS, SOURCE_EXEC

CONFIDENCE = {  # prior chance a complete appeal of this kind is paid; refined by real outcomes later
    "pa_link": 0.9, "pa_overlooked": 0.85, "emergency": 0.8, "price_contract": 0.85, "price_history": 0.6,
    "eligibility": 0.85, "coverage_contract": 0.75, "coverage_history": 0.55, "filing": 0.85, "duplicate": 0.75,
    "followup": 0.6, "documents": 0.9, "necessity": 0.6, "necessity_unseen": 0.7, "quantity": 0.8, "validity": 0.8,
    "coding": 0.8, "fix_resend": 0.9,
    "emergency_planned": 0.6,  # a usually planned service at an emergency visit: the payer may say it could have waited
}
# services usually planned, whose place in an emergency visit's care a clinician judges (an impacted wisdom tooth taken
# out at an emergency visit); the rest of an emergency visit's services are its emergency care
PLANNED_KINDS = (DENTAL,)
HISTORY_MIN_PAID = 1  # payments of the same service by the same payer (other claims) ...
HISTORY_MIN_SHARE = 0.8  # ... that make up at least this share of its decisions on it (so a one-off mistake never counts)
IMAGING = re.compile(r"\bMRI\b|\bCT\b|\bPET\b|X-?RAY|ULTRASOUND|\bUS\b|SCAN|MAMMO|DOPPLER")
DOCS_FOR_CODE = {"SE-1-6": ("lab_result", "radiology_report"), "SE-1-8": ("treatment_plan",), "SE-1-2": ("clinical_note",)}
CODING = {  # the diagnosis sent does not fit this part of the claim: a coder's fix, no clinician and no letter
    "AD-1-1": ("the provider type", "نوع مقدم الخدمة"), "AD-1-2": ("the clinician's specialty", "تخصص الطبيب"),
    "AD-1-3": ("the encounter type", "نوع الزيارة"), "AD-1-4": ("the service", "الخدمة"),
}
CORRECTION_CODES = (*CODING, "SE-1-7", "CV-1-3")  # wrong information on the claim itself (the NPHIES re-submission guide)
# codes one named paper answers (rcm.recovery_agent.router): read, it becomes the appeal's evidence (as SE and MN)
PAPER_CODES = ("BE-1-2", "CV-1-5", "CV-3-2", "CV-4-8")
QUOTED_CODES = ("CV-1-5", "CV-3-2", "CV-4-8")  # answered by sentences of the paper, like medical necessity
MN_FLOOR = 100.0  # SAR: under it a medical-necessity line is never sent to a doctor (change plan C18; editable)


@dataclass
class Finding:
    action: str
    route: str | None = None
    assertions: list[Assertion] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)  # everything the letter may cite, in reading order
    attachments: list[str] = field(default_factory=list)
    corrections: dict = field(default_factory=dict)
    confidence: float = 0.0
    label: str = ""  # what the agent concluded, e.g. "approval exists, not linked"
    note: str = ""  # one line for the reviewer
    tasks: list[dict] = field(default_factory=list)  # {"kind", "owner", "text", "text_ar", "item_seq"}
    note_ar: str = ""  # the reviewer's line in Arabic


class Investigator:
    def __init__(self, tools: Toolbox, case: CaseView, approval_lookup: bool = True,
                 fallback_reader: Callable[[list[DocView], dict[int, str], int], list[reader.Hit]] | None = None) -> None:
        self.tools, self.case = tools, case
        self.services = {i.seq: i.service_name for i in case.items}
        self.approval_lookup = approval_lookup  # False when the hospital system records every approval
        self.fallback_reader = fallback_reader  # a language-model reader for records the rules cannot read

    def investigate(self, denied: DeniedItem, code: str | None = None) -> Finding:
        return self._no_cancel(self._investigate(denied, code))

    def _investigate(self, denied: DeniedItem, code: str | None) -> Finding:
        errors = [c for c in (denied.item.last.get("reason_codes") or []) if is_error_code(c)] if denied.item.decisions else []
        if errors and code is None:  # NPHIES refused the message itself: never adjudicated
            return self._fix_resend(denied, errors)
        code = code or denied.code
        if code in CORRECTION_CODES:
            return self._coding(denied, code)
        if code is None:
            return Finding(ACTION_ASK_REASON, label="no reason given",
                           note="The payer gave no usable reason; ask for it (CHI Executive Regulation art. 98).",
                           note_ar="لم تذكر شركة التأمين سببًا واضحًا للرفض: اطلب السبب (المادة 98 من اللائحة التنفيذية).")
        family = code[:2]
        if code == "BE-1-4":
            return self._authorization(denied)
        if code == "BE-1-5":
            return self._authorization_quantity(denied)
        if code == "AD-2-6":
            return self._authorization_validity(denied)
        if code == "BE-1-3":
            return self._price(denied)
        if code == "AD-2-5":
            return self._filing(denied)
        if code in ("CV-2-1", "AD-2-3"):
            return self._eligibility(denied)
        if code == "CV-1-4":
            return self._coverage(denied)
        if code == "AD-2-4":
            return self._duplicate(denied)
        if code == "CV-1-9":
            return self._followup(denied)
        if code == "CV-1-8":
            return self._limit_exhausted(denied)
        if code == "CV-1-1":
            return Finding(ACTION_NOT_RECOVERABLE, label="out of network",
                           note="The provider is outside the member's network for this payer: registration checks the network "
                                "at the next visit; no appeal changes it.",
                           note_ar="مقدم الخدمة خارج شبكة المستفيد لدى شركة التأمين هذه: يتحقق التسجيل من الشبكة في الزيارة "
                                   "القادمة، ولا يغيّر الاعتراض ذلك.")
        if code in PAPER_CODES:
            uploaded = self._uploaded(denied, code)
            if uploaded is not None:
                return uploaded
            return self._paper_needed(denied, code)
        if family in ("SE", "MN"):
            uploaded = self._uploaded(denied, code)
            if uploaded is not None:
                return uploaded
        if family == "SE":
            if code == denied.code and denied.code_source == "remark":  # free text never says which document for sure
                return Finding(ACTION_ASK_REASON, label="document not named",
                               note="The remark does not say which document is missing; ask the payer for the reason code.",
                               note_ar="الملاحظة لا تحدد المستند الناقص: اطلب من شركة التأمين رمز السبب.")
            return self._documents(denied, code)
        if family == "MN":
            return self._necessity(denied)
        return Finding(ACTION_REVIEW, label=f"no playbook for {code}",
                       note=f"Reason {code} needs a specialist's review of the payer's reason and source record before choosing a correction, supported appeal or closure.",
                       note_ar=f"السبب {code} يحتاج تقييم مختص: راجع سبب التأمين والسجل الأصلي قبل اختيار التصحيح أو الاعتراض المدعوم أو الإغلاق.")

    def _limit_exhausted(self, denied: DeniedItem) -> Finding:
        """The member's annual limit or sub-limit was used up: the payer will not pay whatever is written, so the amount
        is the patient's to settle and registration checks the remaining limit next time (no appeal)."""
        return Finding(ACTION_NOT_RECOVERABLE, corrections={"kind": "patient_collection"}, label="limit exhausted",
                       note="The member's annual limit or sub-limit was exhausted: the payer will not pay this. Patient "
                            "accounts collect the patient's share, and registration checks the remaining limit at the "
                            "next visit.",
                       note_ar="استُنفد الحد السنوي أو الفرعي للمستفيد: لن تدفع شركة التأمين هذا البند. تحصّل حسابات "
                               "المرضى حصة المريض، ويتحقق التسجيل من الحد المتبقي في الزيارة القادمة.",
                       tasks=[{"kind": "patient_collection", "owner": "patient_accounts", "item_seq": denied.item.seq,
                               "text": "Collect the patient's share for this item; the payer's limit is exhausted.",
                               "text_ar": "حصّل حصة المريض عن هذا البند؛ استُنفد حد شركة التأمين."}])

    # ---- the claim's own information -------------------------------------------------------------------------------
    def _fix_resend(self, denied: DeniedItem, errors: list[str]) -> Finding:
        names = "; ".join(f"{c} {error_name(c)}" for c in errors)
        return Finding(ACTION_CORRECT, corrections={"kind": "fix_resend", "errors": errors}, label="refused by NPHIES",
                       confidence=CONFIDENCE["fix_resend"],
                       note=f"NPHIES refused the message before the payer read it: {names}. Correct that field and send the "
                            "claim again; it was never adjudicated, so nothing is cancelled and no letter is needed.",
                       note_ar=f"رفضت منصة نفيس الرسالة قبل أن تصل إلى شركة التأمين: {iso(names)}. صحّح هذا الحقل وأعد "
                               "إرسال المطالبة؛ لم تُقيَّم أصلًا، فلا يُلغى شيء ولا حاجة لخطاب.",
                       tasks=[{"kind": "correction", "owner": "billing", "item_seq": denied.item.seq,
                               "text": f"Correct the field NPHIES refused ({names}) and send the claim again.",
                               "text_ar": f"صحّح الحقل الذي رفضته نفيس ({iso(names)}) وأعد إرسال المطالبة."}])

    def _coding(self, denied: DeniedItem, code: str) -> Finding:
        item = denied.item
        service = f"{item.service_code} {item.service_name}".strip()
        if code == "SE-1-7":
            en = "The type of each diagnosis (principal or secondary) is missing or wrong on the claim; the coder marks each " \
                 "diagnosis's type as recorded for the visit."
            ar = "نوع كل تشخيص (رئيسي أو ثانوي) ناقص أو خاطئ في المطالبة؛ يحدد المرمّز نوع كل تشخيص كما سُجّل للزيارة."
        elif code == "CV-1-3":
            en = f"The payer does not cover the diagnosis sent; the coder checks whether a covered diagnosis recorded for the " \
                 f"visit explains {service}. If none does, the denial stands."
            ar = f"لا تغطي شركة التأمين التشخيص المرسل؛ يتحقق المرمّز من وجود تشخيص مغطى مسجل للزيارة يفسّر {iso(service)}. " \
                 "وإن لم يوجد فالرفض قائم."
        else:
            what_en, what_ar = CODING[code]
            en = f"The diagnosis sent does not fit {what_en}; the coder checks the diagnoses recorded for this visit and " \
                 f"puts first the one that explains {service}."
            ar = f"التشخيص المرسل لا يتوافق مع {what_ar}؛ يراجع المرمّز التشخيصات المسجلة لهذه الزيارة ويضع أولًا التشخيص " \
                 f"الذي يفسّر {iso(service)}."
        return Finding(ACTION_CORRECT, ROUTE_CORRECTED, corrections={"kind": "coding", "code": code},
                       confidence=CONFIDENCE["coding"], label="coding correction", note=en, note_ar=ar,
                       tasks=[{"kind": "correction", "owner": "coder", "item_seq": item.seq, "text": en, "text_ar": ar}])

    def _no_cancel(self, f: Finding) -> Finding:
        """How a correction goes. Never a cancel of a claim the payer paid part of: NPHIES reverses a cancelled claim's
        adjudication, paid items included (IG cancel use case); a partial approval is answered by a Communication
        "re-adjudication" naming the item (the NPHIES re-submission guide's own example)."""
        if f.route != ROUTE_CORRECTED:
            return f
        paid = self.case.paid_items
        if not paid:
            if f.action == ACTION_CORRECT:
                f.note += " Then the claim is cancelled (reason WI, wrong information) and sent again as a new claim."
                f.note_ar += " ثم تُلغى المطالبة (السبب WI، معلومة خاطئة) وتُرسل من جديد كمطالبة جديدة."
            return f
        items = ", ".join(str(s) for s in paid)
        refs = ", ".join(f.corrections.get("pa_refs", []))
        what_en = f"approval {refs}" if refs else "the correction"
        what_ar = f"الموافقة {refs}" if refs else "التصحيح"
        f.route = ROUTE_JUSTIFIED
        f.corrections = {**f.corrections, "no_cancel": paid}
        if f.action == ACTION_APPEAL and refs:
            f.note = f"Approval {refs} covers the service."
            f.note_ar = f"الموافقة {refs} تغطي الخدمة."
        f.note += (f" The payer approved item(s) {items} of this claim, so it is not cancelled (a cancel reverses adjudication): "
                   f"{what_en} goes in a re-adjudication Communication for this item.")
        f.note_ar += (f" قبلت شركة التأمين البند(ين) {items} من هذه المطالبة، فلا تُلغى (الإلغاء يعكس قرار التقييم): يُرسل "
                      f"{what_ar} في رسالة Communication لإعادة التقييم لهذا البند.")
        return f

    # ---- prior authorization ---------------------------------------------------------------------------------------
    def _approvals(self, denied: DeniedItem) -> list[Evidence]:
        c = self.case
        return self.tools.find_approvals(c.member_key, c.payer, denied.item.service_code, c.service_date,
                                         (c.claim_ref, denied.item.seq))

    def _authorization(self, denied: DeniedItem) -> Finding:
        emergency = self._emergency(denied)
        if emergency is not None:
            return emergency
        approvals = self._approvals(denied)
        valid = [a for a in approvals if a.data["valid_on_date"] and self._available(a, denied)]
        if valid:
            pa = valid[0]
            claim = self.case.evidence
            asserts = [Assertion("pa_exists", denied.item.seq, [pa.id]),
                       Assertion("pa_valid_on_service_date", denied.item.seq, [pa.id])]
            if pa.data["approved_qty"] >= denied.item.quantity:
                asserts.append(Assertion("quantity_within_approval", denied.item.seq, [pa.id]))
            if pa.data["pa_ref"] in self.case.pa_refs:
                asserts.append(Assertion("pa_on_claim", denied.item.seq, [pa.id, claim.id]))
                return Finding(ACTION_APPEAL, ROUTE_JUSTIFIED, asserts, [pa, claim], confidence=CONFIDENCE["pa_overlooked"],
                               label="approval on the claim, overlooked",
                               note=f"The claim carried approval {pa.data['pa_ref']}, valid on the service date.",
                               note_ar=f"حملت المطالبة الموافقة {pa.data['pa_ref']} وكانت سارية في تاريخ الخدمة.")
            return Finding(ACTION_APPEAL, ROUTE_CORRECTED, asserts, [pa], corrections={"pa_refs": [pa.data["pa_ref"]]},
                           confidence=CONFIDENCE["pa_link"], label="approval exists, not linked",
                           note=f"Approval {pa.data['pa_ref']} covers the service; resubmit with it referenced.",
                           note_ar=f"الموافقة {pa.data['pa_ref']} تغطي الخدمة: أعد رفع المطالبة مع ذكر رقمها.")
        near = next((a for a in approvals if a.data.get("near_date")), None)
        if near is not None and not any(a.data["valid_on_date"] for a in approvals):
            return self._confirm_approval(denied, near)
        if any(a.data["valid_on_date"] for a in approvals):
            pa = next(a for a in approvals if a.data["valid_on_date"])
            return Finding(ACTION_NOT_RECOVERABLE, evidence=[pa], label="approval used by another claim",
                           note=f"Approval {pa.data['pa_ref']} was used by another claim of this member; none is left for this item.",
                           note_ar=f"استُخدمت الموافقة {pa.data['pa_ref']} في مطالبة أخرى للمستفيد نفسه: لم يتبقَّ منها شيء لهذا البند.")
        if approvals:
            pa = approvals[0]
            return Finding(ACTION_NOT_RECOVERABLE, evidence=[pa], label="approval not valid on the service date",
                           note=f"Approval {pa.data['pa_ref']} was valid until {pa.data['valid_until']}, before the service.",
                           note_ar=f"كانت الموافقة {pa.data['pa_ref']} سارية حتى {pa.data['valid_until']}، أي قبل تاريخ الخدمة.")
        if not self.approval_lookup:
            return Finding(ACTION_NOT_RECOVERABLE, label="no approval",
                           note="No approval exists for this service and the encounter was not an emergency.",
                           note_ar="لا توجد موافقة لهذه الخدمة ولم تكن الزيارة حالة طوارئ.")
        return Finding(ACTION_KNOWLEDGE, label="no approval on file",
                       note="No approval for this service is recorded in the hospital system; check the payer portal before "
                            "closing.",
                       note_ar="لا توجد موافقة لهذه الخدمة في نظام المستشفى: تحقق من بوابة شركة التأمين قبل إغلاق الحالة.",
                       tasks=[{"kind": "approval_lookup", "owner": "authorization", "item_seq": denied.item.seq,
                               "text": f"Check the {self.case.payer} portal for an approval of {denied.item.service_code} for "
                                       f"this member around {self.case.service_date}; record it if one exists.",
                               "text_ar": f"ابحث في بوابة {self.case.payer} عن موافقة للخدمة {denied.item.service_code} لهذا "
                                          f"المستفيد في حدود {self.case.service_date}، وسجّلها إن وُجدت."}])

    def _confirm_approval(self, denied: DeniedItem, pa: Evidence) -> Finding:
        """An approval issued shortly after the service (after midnight, the next morning): likely this visit's, but only
        a person may say so (change plan C7). Confirmed, it is treated as valid on the date and the line goes on."""
        d = pa.data
        days = (d["decided_on"] - self.case.service_date).days
        return Finding(ACTION_REVIEW, evidence=[pa], corrections={"confirm_pa": d["pa_ref"]},
                       label="approval near the service date",
                       note=f"Approval {d['pa_ref']} for this service was issued on {d['decided_on']}, {days} day(s) after the "
                            f"service, valid until {d['valid_until']}. If it is this visit's approval (an emergency or an "
                            "admission approved after the service), confirm it and the line is answered with it.",
                       note_ar=f"صدرت الموافقة {d['pa_ref']} لهذه الخدمة في {d['decided_on']}، بعد الخدمة بـ {days} يوم، وهي "
                               f"سارية حتى {d['valid_until']}. إن كانت موافقة هذه الزيارة (طوارئ أو تنويم وُوفق عليه بعد "
                               "الخدمة) فأكّدها ويُرد على البند بها.")

    def _available(self, pa: Evidence, denied: DeniedItem) -> bool:
        """The approval still covers this item once what other claims used under it is taken off."""
        c = self.case
        used = self.tools.approval_used(c.member_key, c.payer, pa.data["pa_ref"], denied.item.service_code, c.claim_ref)
        return pa.data["approved_qty"] - used >= min(denied.item.quantity, pa.data["approved_qty"]) - 1e-9 and (
            used == 0 or pa.data["pa_ref"] in c.pa_refs)

    def _emergency(self, denied: DeniedItem) -> Finding | None:
        """The record shows an emergency: its care needed no prior approval (CHI Executive Regulation 94 and 103, the
        contract's emergency clause). The note names the document the emergency was read in (any document on file,
        not only a triage note) and speaks for this item only; a usually planned service (PLANNED_KINDS) is argued
        the same way, but the claims physician decides first whether it was part of the emergency care."""
        hits = reader.emergencies(self.case.documents)
        if not hits:
            return None
        hit = hits[0]
        section = self.tools.section(hit.doc, hit.section)
        rules = [r for r in (self.tools.regulation(SOURCE_EXEC, "103"), self.tools.regulation(SOURCE_EXEC, "94")) if r]
        clause = self.tools.clauses(self.case.payer, self.case.service_date, ("emergency",))
        proof = [section.id] + [r.id for r in rules] + [c.id for c in clause[:1]]
        item = denied.item
        paper, paper_ar = document_name(hit.doc.doc_type), document_name(hit.doc.doc_type, "ar")
        where, where_ar = f"The {paper} ({hit.doc.doc_ref})", f"يوثق {paper_ar} ({iso(hit.doc.doc_ref)})"
        finding = Finding(ACTION_APPEAL, ROUTE_JUSTIFIED, [Assertion("emergency_case", None, proof)],
                          [section, *rules, *clause[:1]], attachments=[hit.doc.doc_ref],
                          confidence=CONFIDENCE["emergency"], label="emergency: no approval needed",
                          note=f"{where} records an emergency; emergency care needs no prior approval (item {item.seq}).",
                          note_ar=f"{where_ar} أن الحالة طارئة، والرعاية الطارئة لا تحتاج موافقة مسبقة (البند {item.seq}).")
        if service_kind(item) not in PLANNED_KINDS:
            return finding
        name = item.service_name or item.service_code
        finding.confidence = CONFIDENCE["emergency_planned"]
        finding.label = "emergency visit, planned-type service: the claims physician decides"
        finding.note = (f"{where} records an emergency, but {name} is usually planned: the claims physician confirms it "
                        f"was part of the emergency care before it is sent, or closes the line (item {item.seq}).")
        finding.note_ar = (f"{where_ar} أن الحالة طارئة، لكن {iso(name)} خدمة تُجدول عادةً: يؤكد طبيب التأمين أنها كانت "
                           f"جزءًا من الرعاية الطارئة قبل الإرسال، أو يغلق البند (البند {item.seq}).")
        finding.tasks = [{"kind": TASK_EMERGENCY_CARE, "owner": "physician", "item_seq": item.seq,
                          "text": f"Was {name} part of the emergency care at this visit, or could it have waited for an "
                                  "approval? Send the appeal only if it was.",
                          "text_ar": f"هل كانت {iso(name)} جزءًا من الرعاية الطارئة في هذه الزيارة، أم كان يمكن أن تنتظر "
                                     "الموافقة؟ لا يُرسل الاعتراض إلا إن كانت كذلك."}]
        return finding

    def _authorization_quantity(self, denied: DeniedItem) -> Finding:
        valid = [a for a in self._approvals(denied) if a.data["valid_on_date"]]
        if valid and valid[0].data["approved_qty"] >= denied.item.quantity:
            pa = valid[0]
            return Finding(ACTION_APPEAL, ROUTE_JUSTIFIED, [Assertion("quantity_within_approval", denied.item.seq, [pa.id]),
                                                             Assertion("pa_exists", denied.item.seq, [pa.id])],
                           [pa], confidence=CONFIDENCE["quantity"], label="quantity within the approval",
                           note=f"Approval {pa.data['pa_ref']} allows {pa.data['approved_qty']:g}; {denied.item.quantity:g} were billed.",
                           note_ar=f"تسمح الموافقة {pa.data['pa_ref']} بكمية {pa.data['approved_qty']:g}، وفُوتر {denied.item.quantity:g}.")
        billed = f"{denied.item.quantity:g}"
        if valid:
            allowed = f"{valid[0].data['approved_qty']:g}"
            note = f"Billed {billed}; the approval allowed {allowed}. The excess is not payable."
            note_ar = f"فُوتر {billed} والموافقة تسمح بـ {allowed}: الزيادة غير مستحقة."
        else:  # BE-1-5 is "inconsistent with the approval": name what does not match
            c = self.case
            others = [x for x in self.tools.member_approvals(c.member_key, c.payer, c.service_date)
                      if x != denied.item.service_code]
            if others:
                note = (f"The approval on file for {c.service_date} covers {', '.join(others)}, not "
                        f"{denied.item.service_code}: the approvals team checks which service was approved.")
                note_ar = (f"الموافقة المسجلة في {c.service_date} تغطي {'، '.join(others)} وليس "
                           f"{denied.item.service_code}: يتحقق فريق الموافقات من الخدمة الموافق عليها.")
            else:
                note = f"Billed {billed} with no valid approval: not payable."
                note_ar = f"فُوتر {billed} دون موافقة سارية: غير مستحق."
        return Finding(ACTION_NOT_RECOVERABLE, evidence=valid[:1], label="quantity above the approval", note=note,
                       note_ar=note_ar)

    def _authorization_validity(self, denied: DeniedItem) -> Finding:
        approvals = self._approvals(denied)
        valid = [a for a in approvals if a.data["valid_on_date"]]
        if valid:
            pa = valid[0]
            return Finding(ACTION_APPEAL, ROUTE_JUSTIFIED, [Assertion("pa_valid_on_service_date", denied.item.seq, [pa.id]),
                                                             Assertion("pa_exists", denied.item.seq, [pa.id])],
                           [pa], confidence=CONFIDENCE["validity"], label="approval valid on the service date",
                           note=f"Approval {pa.data['pa_ref']} was valid until {pa.data['valid_until']}.",
                           note_ar=f"كانت الموافقة {pa.data['pa_ref']} سارية حتى {pa.data['valid_until']}.")
        when = approvals[0].data["valid_until"] if approvals else None
        return Finding(ACTION_NOT_RECOVERABLE, evidence=approvals[:1], label="approval expired",
                       note=f"The approval expired on {when} before the service." if when else "No approval was found.",
                       note_ar=f"انتهت الموافقة في {when} قبل تاريخ الخدمة." if when else "لم يُعثر على موافقة.")

    # ---- contract and billing ----------------------------------------------------------------------------------------
    def _price(self, denied: DeniedItem) -> Finding:
        c, item = self.case, denied.item
        paid = float(item.last["approved_amount"] or 0.0)
        row = self.tools.contract_price(c.payer, item.service_code, c.service_date)
        if row is not None:
            if item.unit_price > row.data["price"] + 0.005:
                return Finding(ACTION_NOT_RECOVERABLE, evidence=[row], label="billed above the contract price",
                               note=f"Billed SAR {item.unit_price:.2f} per unit; the contract price is SAR {row.data['price']:.2f}.",
                               note_ar=f"فُوتر {item.unit_price:.2f} ريال للوحدة، وسعر العقد {row.data['price']:.2f} ريال.")
            if paid + 0.005 >= item.amount:
                return Finding(ACTION_REVIEW, evidence=[row], label="price denial without a cut", note="Nothing was cut.",
                               note_ar="لم يُخصم شيء.")
            proof = [row]
            if row.data["effective_from"] > row.data["contract_start"]:
                amendment = [x for x in self.tools.clauses(c.payer, c.service_date, ("pricing",))
                             if x.data["meaning"].get("amendment_effective_from") == row.data["effective_from"].isoformat()]
                proof += amendment[:1]
            history = self.tools.paid_items(c.payer, item.service_code, since=row.data["effective_from"],
                                            unit_price=item.unit_price, exclude=c.claim_ref, limit=2)
            ids = [e.id for e in proof + history]
            return Finding(ACTION_APPEAL, ROUTE_DISPUTE,
                           [Assertion("billed_at_contract_price", item.seq, ids), Assertion("contract_price_above_paid", item.seq, ids)],
                           proof + history, confidence=CONFIDENCE["price_contract"], label="payer applied a lower price",
                           note=f"Contract price on {c.service_date}: SAR {row.data['price']:.2f}; the payer approved SAR {paid:.2f} "
                                f"for {item.quantity:g} unit(s).",
                           note_ar=f"سعر العقد في {c.service_date}: {row.data['price']:.2f} ريال، وقبلت شركة التأمين {paid:.2f} "
                                   f"ريال عن {item.quantity:g} وحدة.")
        history = self.tools.paid_items(c.payer, item.service_code, unit_price=item.unit_price, exclude=c.claim_ref, limit=3)
        if history:  # paid at exactly this unit price: the payer's own price
            ids = [e.id for e in history]
            return Finding(ACTION_APPEAL, ROUTE_DISPUTE,
                           [Assertion("billed_at_contract_price", item.seq, ids), Assertion("contract_price_above_paid", item.seq, ids)],
                           history, confidence=CONFIDENCE["price_history"], label="payer paid this price elsewhere",
                           note=f"No contract on file; {c.payer} paid {item.service_code} at SAR {item.unit_price:.2f} on other claims.",
                           note_ar=f"لا يوجد عقد مسجل، ودفعت {c.payer} الخدمة {item.service_code} بسعر {item.unit_price:.2f} ريال "
                                   "في مطالبات أخرى.")
        return self._missing_knowledge((f"the {c.payer} contract price list", f"قائمة أسعار عقد {c.payer}"),
                                       ("No contract price on file and no consistent payment history at this price.",
                                        "لا يوجد سعر عقد مسجل ولا سجل دفع ثابت بهذا السعر."))

    @staticmethod
    def _missing_knowledge(what: tuple[str, str], note: tuple[str, str]) -> Finding:
        """(English, Arabic) pairs: what the admin must upload, and why."""
        return Finding(ACTION_KNOWLEDGE, label="knowledge not on file", note=note[0], note_ar=note[1],
                       tasks=[{"kind": "upload", "owner": "admin", "text": f"Upload {what[0]} to decide this denial.",
                               "text_ar": f"ارفع {what[1]} للبت في هذا الرفض."}])

    # ---- administrative ------------------------------------------------------------------------------------------
    def _filing(self, denied: DeniedItem) -> Finding:
        c = self.case
        lag = (c.submitted_on - c.service_date).days
        if not c.submission_known or lag < 0:  # no date to argue with: never state when the claim was filed
            en = ("The sheet gives no submission date for this claim, so nobody can say whether it was filed in time. "
                  "Add the date the claim was sent to the payer, then decide: appeal if it was within the window, "
                  "close if it was late." if not c.submission_known else
                  f"The submission date on file ({c.submitted_on}) is before the service date ({c.service_date}). "
                  "Correct the dates before this late-submission denial is answered.")
            ar = ("لا يذكر الملف تاريخ رفع هذه المطالبة، فلا يمكن القول إنها رُفعت في الموعد. أضف تاريخ إرسال المطالبة إلى "
                  "شركة التأمين ثم قرّر: اعتراض إن كانت ضمن المدة، وإغلاق إن كانت متأخرة." if not c.submission_known else
                  f"تاريخ الرفع المسجل ({c.submitted_on}) يسبق تاريخ الخدمة ({c.service_date}). صحّح التاريخين قبل الرد "
                  "على رفض التأخر في الرفع.")
            return Finding(ACTION_REVIEW, evidence=[c.evidence], label="submission date missing or wrong", note=en,
                           note_ar=ar, tasks=[{"kind": "review", "owner": "billing", "item_seq": denied.item.seq,
                                               "text": en, "text_ar": ar}])
        sources: list[tuple[int, Evidence]] = []
        for clause in self.tools.clauses(c.payer, c.service_date, ("submission",)):
            days = clause.data["meaning"].get("filing_window_days")
            if days:
                sources.append((int(days), clause))
        setting = self.tools.payer_setting(c.payer, "filing_window_days")
        if setting is not None:
            sources.append((int(setting.data["value"]), setting))
        contractual = bool(sources)
        regulation = self.tools.regulation(SOURCE_EXEC, "90-7")
        if regulation is not None:
            sources.append((FILING_DAYS, regulation))
        within = [e for days, e in sources if days >= lag]
        if within and (contractual or lag <= FILING_DAYS):
            ids = [c.evidence.id] + [e.id for e in within]
            return Finding(ACTION_APPEAL, ROUTE_DISPUTE, [Assertion("submitted_within_window", None, ids)],
                           [c.evidence, *within], confidence=CONFIDENCE["filing"], label="submitted in time",
                           note=f"Submitted {lag} days after the service, within the window.",
                           note_ar=f"رُفعت المطالبة بعد {lag} يومًا من الخدمة، ضمن المدة المسموحة.")
        if not contractual and lag > FILING_DAYS:
            return self._missing_knowledge(
                (f"the {c.payer} contract (submission window)", f"عقد {c.payer} (مدة رفع المطالبات)"),
                (f"Submitted {lag} days after the service: late under the national 30-day rule unless the contract allows "
                 "longer.", f"رُفعت المطالبة بعد {lag} يومًا من الخدمة: متأخرة وفق الحد النظامي 30 يومًا ما لم يسمح العقد "
                            "بمدة أطول."))
        return Finding(ACTION_NOT_RECOVERABLE, evidence=[c.evidence], label="submitted late",
                       note=f"Submitted {lag} days after the service, beyond the window.",
                       note_ar=f"رُفعت المطالبة بعد {lag} يومًا من الخدمة، بعد انتهاء المدة المسموحة.")

    def _eligibility(self, denied: DeniedItem) -> Finding:
        c = self.case
        policy = self.tools.policy(c.member_key, c.payer)
        if policy is None:
            return Finding(ACTION_REVIEW, label="no coverage record", note="No coverage record on file; check eligibility.",
                           note_ar="لا يوجد سجل تغطية للمستفيد: تحقق من الأهلية.")
        if policy.data["start"] <= c.service_date <= policy.data["end"]:
            return Finding(ACTION_APPEAL, ROUTE_JUSTIFIED, [Assertion("member_covered_on_service_date", None, [policy.id])],
                           [policy], confidence=CONFIDENCE["eligibility"], label="member covered",
                           note=f"Coverage ran from {policy.data['start']} to {policy.data['end']}.",
                           note_ar=f"كانت التغطية سارية من {policy.data['start']} إلى {policy.data['end']}.")
        return Finding(ACTION_NOT_RECOVERABLE, evidence=[policy], label="member not covered",
                       note=f"Coverage ran from {policy.data['start']} to {policy.data['end']}, not on {c.service_date}.",
                       note_ar=f"كانت التغطية سارية من {policy.data['start']} إلى {policy.data['end']}، وليس في {c.service_date}.")

    def _coverage(self, denied: DeniedItem) -> Finding:
        c, item = self.case, denied.item
        clauses = self.tools.clauses(c.payer, c.service_date, ("coverage",))
        schedule = next((x for x in clauses if "exclusions" in x.data["meaning"]), None)
        if schedule is not None:
            if item.service_code in schedule.data["meaning"]["exclusions"]:
                return Finding(ACTION_NOT_RECOVERABLE, evidence=[schedule], label="service excluded",
                               note=f"{item.service_code} is excluded in clause {schedule.data['ref']}.",
                               note_ar=f"الخدمة {item.service_code} مستثناة في البند {schedule.data['ref']}.")
            general = [x for x in clauses if x is not schedule and x.data["meaning"].get("exclusions_schedule")]
            proof = [schedule, *general[:1]]
            return Finding(ACTION_APPEAL, ROUTE_DISPUTE, [Assertion("service_covered", item.seq, [e.id for e in proof])],
                           proof, confidence=CONFIDENCE["coverage_contract"], label="service covered by the contract",
                           note=f"{item.service_code} is not among the contract's exclusions.",
                           note_ar=f"الخدمة {item.service_code} ليست ضمن استثناءات العقد.")
        stats = self.tools.service_stats(c.payer, item.service_code, exclude=c.claim_ref)
        history = self.tools.paid_items(c.payer, item.service_code, exclude=c.claim_ref, limit=2)
        decided = stats["paid"] + stats["not_covered"]
        if len(history) >= HISTORY_MIN_PAID and decided and stats["paid"] / decided >= HISTORY_MIN_SHARE:
            return Finding(ACTION_APPEAL, ROUTE_DISPUTE, [Assertion("service_covered", item.seq, [e.id for e in history])],
                           history, confidence=CONFIDENCE["coverage_history"], label="payer pays this service",
                           note=f"No contract on file; {c.payer} approved {item.service_code} on {stats['paid']} of {decided} claims.",
                           note_ar=f"لا يوجد عقد مسجل، وقبلت {c.payer} الخدمة {item.service_code} في {stats['paid']} من أصل "
                                   f"{decided} مطالبة.")
        return self._missing_knowledge(
            (f"the {c.payer} contract (covered services and exclusions)", f"عقد {c.payer} (الخدمات المغطاة والاستثناءات)"),
            ("No contract on file and no consistent payment history for this service.",
             "لا يوجد عقد مسجل ولا سجل دفع ثابت لهذه الخدمة."))

    def _duplicate(self, denied: DeniedItem) -> Finding:
        c, item = self.case, denied.item
        history = self.tools.claim_history(c.member_key, c.payer, item.service_code, exclude=c.claim_ref)
        same_day = [h for h in history if h.data["service_date"] == c.service_date and h.data["outcome"] == "approved"]
        if same_day:
            en = (f"A matching service was approved on {same_day[0].data['claim_ref']} on the same date. This does not "
                  "prove a duplicate. Compare encounter, order, time, units and laterality against the source record "
                  "before choosing an appeal or write-off.")
            ar = (f"خدمة مماثلة مقبولة في المطالبة {same_day[0].data['claim_ref']} بالتاريخ نفسه. هذا لا يثبت التكرار. "
                  "قارن الزيارة وطلب الخدمة ووقتها وكميتها والجهة المعالجة بالسجل الأصلي قبل قرار الاعتراض أو الشطب.")
            return Finding(ACTION_REVIEW, evidence=same_day[:1], label="possible duplicate needs source review",
                           note=en, note_ar=ar, tasks=[{"kind": "review", "owner": "coder", "item_seq": item.seq,
                                                       "text": en, "text_ar": ar}])
        other_day = [h for h in history if h.data["service_date"] != c.service_date]
        this = self.tools.item_evidence(c.claim_ref, item.seq)
        if other_day and this is not None:
            closest = min(other_day, key=lambda h: abs((h.data["service_date"] - c.service_date).days))
            en = (f"The other {item.service_code} has date {closest.data['service_date']} instead of {c.service_date}. "
                  "Different dates alone do not prove distinct services. Check the source encounter and service order "
                  "before asserting that this is not a duplicate.")
            ar = (f"الخدمة {item.service_code} الأخرى بتاريخ {closest.data['service_date']} بدلًا من {c.service_date}. "
                  "اختلاف التاريخين وحده لا يثبت اختلاف الخدمتين. راجع الزيارة وطلب الخدمة الأصلي قبل الاعتراض على التكرار.")
            return Finding(ACTION_REVIEW, evidence=[this, closest], label="date difference needs source review",
                           note=en, note_ar=ar, tasks=[{"kind": "review", "owner": "coder", "item_seq": item.seq,
                                                       "text": en, "text_ar": ar}])
        return Finding(ACTION_ASK_REASON, label="duplicate not found",
                       note="No other claim of this service was found; ask the payer which claim it duplicates.",
                       note_ar="لم يُعثر على مطالبة أخرى لهذه الخدمة: اسأل شركة التأمين عن المطالبة التي تعدّها مكررة.")

    def _followup(self, denied: DeniedItem) -> Finding:
        c, item = self.case, denied.item
        history = [h for h in self.tools.claim_history(c.member_key, c.payer, item.service_code, exclude=c.claim_ref)
                   if 0 < (c.service_date - h.data["service_date"]).days < 15 and h.data["outcome"] == "approved"]
        if not history:
            return Finding(ACTION_REVIEW, label="no paid visit in the follow-up period",
                           note="No paid consultation in the 14 days before; a person checks the payer's basis.",
                           note_ar="لا توجد استشارة مدفوعة خلال الأيام الأربعة عشر السابقة: يراجع أحد الموظفين أساس قرار شركة التأمين.")
        prior = history[-1]
        notes = [d for d in c.documents if d.doc_type == "clinical_note"]
        hits = reader.new_conditions(notes)
        earlier_docs = [d for d in self.tools.other_claim_documents(prior.data["claim_ref"]) if d.doc_type == "clinical_note"]
        earlier = reader.chief_complaint(earlier_docs[0]) if earlier_docs else ""
        now = reader.chief_complaint(notes[0]) if notes else ""
        if hits and earlier_docs and earlier.strip().lower() != now.strip().lower():
            section = self.tools.section(hits[0].doc, hits[0].section)
            prior_section = self.tools.section(earlier_docs[0], earlier_docs[0].sections[0]["ref"])
            return Finding(ACTION_APPEAL, ROUTE_JUSTIFIED, [Assertion("new_condition", item.seq, [section.id, prior_section.id])],
                           [section, prior_section, prior], attachments=[hits[0].doc.doc_ref],
                           confidence=CONFIDENCE["followup"], label="new condition",
                           note=f"This visit was for a new complaint; the visit on {prior.data['service_date']} was for another.",
                           note_ar=f"كانت هذه الزيارة لشكوى جديدة، أما زيارة {prior.data['service_date']} فكانت لشكوى أخرى.")
        return Finding(ACTION_NOT_RECOVERABLE, evidence=[prior], label="follow-up of the same condition",
                       note=f"A paid consultation on {prior.data['service_date']} for the same condition is within 14 days.",
                       note_ar=f"توجد استشارة مدفوعة في {prior.data['service_date']} للحالة نفسها خلال 14 يومًا.")

    # ---- documentation and medical necessity ---------------------------------------------------------------------------
    def _uploaded(self, denied: DeniedItem, code: str) -> Finding | None:
        """The paper a person uploaded for this item, when the agent read it and found what the payer needs (the
        two-stage intake, rcm.recovery_agent.triage): its quoted sentences are the evidence."""
        found = self.tools.resolution(self.case.claim_ref, denied.item.seq)
        if not found or not found["sufficient"]:
            return None
        doc = next((d for d in self.case.documents if d.doc_ref == found["doc_ref"]), None)
        if doc is None:
            return None
        necessity = code.startswith("MN") or code in QUOTED_CODES
        refs = {s["ref"] for s in doc.sections}
        if necessity:
            evidence = []
            for q in found["quotes"]:
                if q["section"] in refs:
                    original = next(s["text"] for s in doc.sections if s["ref"] == q["section"])
                    quote = re.sub(r"\s+", " ", str(q.get("quote", ""))).strip()
                    if not quote or quote not in re.sub(r"\s+", " ", original).strip():
                        # A prior reading cannot lend an old or invented quote to a changed document.
                        return None
                    section = self.tools.section(doc, q["section"])
                    section.data["quote"] = q["quote"]
                    evidence.append(section)
            if not evidence:
                return None
            key = "necessity_documented"
        else:
            evidence = [self.tools.document(doc)]
            key = "document_available"
        # the payer asked for this paper (a CommunicationRequest, or its remark names it): the answer goes to its request,
        # for a necessity denial too, so the list and the package keep the pathway they showed before the paper
        route = ROUTE_INFORMATION if denied.info_request else ROUTE_JUSTIFIED
        name, name_ar = document_name(doc.doc_type), document_name(doc.doc_type, "ar")
        return Finding(ACTION_APPEAL, route, [Assertion(key, denied.item.seq, [e.id for e in evidence])], evidence,
                       attachments=[doc.doc_ref], confidence=CONFIDENCE["necessity_unseen" if necessity else "documents"],
                       label="uploaded paper answers the payer",
                       note=f"The {name} uploaded for this item ({doc.title}) states what the payer needs; it is sent now.",
                       note_ar=f"المستند المرفوع لهذا البند ({name_ar}: {doc.title}) يذكر ما تحتاجه شركة التأمين، ويُرسل الآن.")


    def _documents(self, denied: DeniedItem, code: str) -> Finding:
        wanted = list(DOCS_FOR_CODE.get(code, ("clinical_note",)))
        asked = (denied.info_request or "").lower()
        if code == "SE-1-6":  # an investigation result: the payer's words, else what the service would need
            if "radiolog" in asked or (not re.search(r"\blab", asked) and IMAGING.search(denied.item.service_name.upper())):
                wanted = ["radiology_report"]
            else:
                wanted = ["lab_result"]
        found = [d for d in self.case.documents if d.doc_type in wanted and reader.has_content(d)]
        if found:
            docs = [self.tools.document(d) for d in found]
            unseen = any(not d.attached for d in found)
            route = ROUTE_INFORMATION if denied.info_request else ROUTE_JUSTIFIED  # no request: a re-adjudication
            return Finding(ACTION_APPEAL, route, [Assertion("document_available", denied.item.seq, [e.id for e in docs])],
                           docs, attachments=[d.doc_ref for d in found], confidence=CONFIDENCE["documents"],
                           label="document on file" + (", not sent before" if unseen else ""),
                           note=f"The requested {', '.join(d.title.lower() for d in found)} is on file and is sent now.",
                           note_ar=f"المستند المطلوب ({'، '.join(document_name(d.doc_type, 'ar') for d in found)}) موجود في "
                                   "الملف ويُرسل الآن.")
        kind = " or ".join(document_name(t) for t in wanted)
        kind_ar = " أو ".join(document_name(t, "ar") for t in wanted)
        return Finding(ACTION_CLINICIAN, label="document missing",
                       note=f"No {kind} is on file; the treating clinician must provide it before anything is sent.",
                       note_ar=f"لم يُعثر في الملف على {kind_ar}: يجب أن يقدّم الطبيب المعالج هذا المستند قبل إرسال أي شيء.",
                       tasks=[{"kind": "document", "owner": "clinician", "item_seq": denied.item.seq,
                               "text": f"Provide the {kind} for {denied.item.service_name} (only what was done and found).",
                               "text_ar": f"قدّم {kind_ar} للخدمة {denied.item.service_name} (بما تم فعلًا وما وُجد فقط)."}])

    def _paper_needed(self, denied: DeniedItem, code: str) -> Finding:
        """A code one paper answers, with no paper read yet: a frequency or refill denial under the floor is not worth a
        doctor's time (the write-off basket); otherwise the paper the router names is asked for."""
        if code in ("CV-3-2", "CV-4-8") and denied.at_stake < self.tools.recovery_setting("mn_floor", MN_FLOOR):
            return Finding(ACTION_NOT_RECOVERABLE, label="below the floor",
                           note=f"SAR {denied.at_stake:.2f}, under the floor for a doctor's time, and no change since the last "
                                "one is on record: written off unless someone has the note at hand.",
                           note_ar=f"{denied.at_stake:.2f} ريال، أقل من الحد الذي يستحق وقت الطبيب، ولا يوجد في الملف تغيير منذ "
                                   "المرة السابقة: يُشطب ما لم تكن الملاحظة في المتناول.")
        return Finding(ACTION_CLINICIAN, label="paper needed",
                       note="One paper answers this denial; it is not on file yet.",
                       note_ar="مستند واحد يرد على هذا الرفض، ولم يُرفع بعد.",
                       tasks=[{"kind": "document", "owner": "clinician", "item_seq": denied.item.seq,
                               "text": f"Provide the paper named for {denied.item.service_name} (only what was done and found).",
                               "text_ar": f"قدّم المستند المطلوب للخدمة {denied.item.service_name} (بما تم فعلًا وما وُجد فقط)."}])

    def _necessity(self, denied: DeniedItem) -> Finding:
        hits = reader.justifications(self.case.documents, self.services, denied.item.seq)
        if not hits and self.fallback_reader is not None:
            hits = self.fallback_reader(self.case.documents, self.services, denied.item.seq)
        if not hits and denied.at_stake < self.tools.recovery_setting("mn_floor", MN_FLOOR):
            return Finding(ACTION_NOT_RECOVERABLE, label="below the floor",
                           note=f"SAR {denied.at_stake:.2f}, under the floor for a doctor's time, and nothing on record says why "
                                "it was needed: written off rather than sent to the doctor.",
                           note_ar=f"{denied.at_stake:.2f} ريال، أقل من الحد الذي يستحق وقت الطبيب، ولا يذكر الملف سبب الحاجة "
                                   "إليه: يُشطب بدل إرساله للطبيب.")
        if hits:
            sections = [self.tools.section(h.doc, h.section) for h in hits]
            for section, hit in zip(sections, hits, strict=True):
                section.data["quote"] = hit.quote
            unseen = any(not h.doc.attached for h in hits)
            return Finding(ACTION_APPEAL, ROUTE_JUSTIFIED,
                           [Assertion("necessity_documented", denied.item.seq, [s.id for s in sections])], sections,
                           attachments=sorted({h.doc.doc_ref for h in hits}),
                           confidence=CONFIDENCE["necessity_unseen" if unseen else "necessity"], label="need documented",
                           note="The record documents why the service was needed" + (" (not sent with the claim)." if unseen else "."),
                           note_ar="يوثق الملف الطبي سبب الحاجة إلى الخدمة" + (" (ولم يُرسل مع المطالبة)." if unseen else "."))
        return Finding(ACTION_CLINICIAN, label="need not documented",
                       note="Nothing in the record says why this service was needed; an appeal now would fail.",
                       note_ar="لا يذكر الملف الطبي سبب الحاجة إلى هذه الخدمة: الاعتراض الآن سيُرفض.",
                       tasks=[{"kind": "document", "owner": "clinician", "item_seq": denied.item.seq,
                               "text": f"Review {denied.item.service_name}: document the clinical indication if it existed at "
                                       "the time (never after the fact without marking it as an addendum).",
                               "text_ar": f"راجع {denied.item.service_name}: وثّق المبرر السريري إن كان موجودًا وقتها "
                                          "(ولا يُضاف لاحقًا إلا كملحق واضح)."}])
