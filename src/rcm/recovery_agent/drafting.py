"""Letters: the package's statements written out in English and Arabic, each factual sentence marked with the evidence
that proves it ([1], [2] ... listed at the end).

Sentences are templates filled only with values the tools returned (approval numbers and dates, contract prices,
clause numbers, coverage dates, quoted record text), so a letter can say nothing its evidence does not. Totals over
several items, day counts computed by us and anything else that is not in an evidence record are left out on purpose.
A language model may later rewrite the prose for tone; the verifier then checks it against the same evidence.
The Arabic letter is Arabic throughout: the payer's Arabic name when the glossary has it, and its evidence list written
from the same values as the English one (quoted record and contract text stays as written).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from rcm.localize.glossary import arabic_name, document_name
from rcm.recovery_agent.intake import DeniedItem
from rcm.recovery_agent.playbooks import Finding
from rcm.recovery_agent.tools import CaseView, Evidence
from rcm.recovery_agent.types import ACTION_APPEAL, ACTION_ASK_REASON, ROUTE_SETTLEMENT
from rcm.world.mechanisms import ROUTE_CORRECTED, ROUTE_DISPUTE, ROUTE_INFORMATION, ROUTE_JUSTIFIED

ROUTE_TITLES = {
    ROUTE_CORRECTED: ("Corrected resubmission (the original is cancelled for wrong information and a new claim refers to "
                      "it as prior)", "إعادة تقديم مصححة (تُلغى المطالبة الأصلية لخطأ في معلوماتها وتشير إليها المطالبة "
                      "الجديدة)"),
    ROUTE_JUSTIFIED: ("Re-adjudication request with supporting information", "طلب إعادة تقييم مع المعلومات الداعمة"),
    ROUTE_INFORMATION: ("Information submission in answer to the payer's request", "تقديم معلومات رداً على طلب الدافع"),
    ROUTE_DISPUTE: ("Dispute under the provider agreement", "اعتراض بموجب اتفاقية تقديم الخدمة"),
    ROUTE_SETTLEMENT: ("Request for referral to the CHI Conciliation and Settlement Center",
                       "طلب إحالة إلى مركز الصلح والتسويات بمجلس الضمان الصحي"),
}
REQUESTS = {
    ROUTE_CORRECTED: ("Please pay the item on the corrected claim.", "نرجو صرف البند على المطالبة المصححة."),
    ROUTE_JUSTIFIED: ("Please reverse the denial and pay the item.", "نرجو إلغاء الرفض وصرف البند."),
    ROUTE_INFORMATION: ("Please review the attached document and pay the item.", "نرجو مراجعة المستند المرفق وصرف البند."),
    ROUTE_DISPUTE: ("Please apply the agreement and pay the amount denied.", "نرجو تطبيق الاتفاقية وصرف المبلغ المرفوض."),
    ROUTE_SETTLEMENT: ("We have not reached agreement on this item and ask that it be referred to the Conciliation and "
                       "Settlement Center.", "لم نصل إلى اتفاق بشأن هذا البند ونطلب إحالته إلى مركز الصلح والتسويات."),
}
QUOTE_CHARS = 300
SOURCES_AR = {"CHI-EXEC": "اللائحة التنفيذية لنظام الضمان الصحي التعاوني", "NPHIES-IG": "دليل تطبيق منصة نفيس",
              "NPHIES-REASONS": "رموز أسباب الرفض في منصة نفيس", "CHI-PA": "قائمة الموافقات المسبقة لمجلس الضمان الصحي"}
SETTINGS_AR = {"resubmission_window_days": "مدة إعادة التقديم بالأيام", "pa_threshold_sar": "حد الموافقة المسبقة بالريال"}
OUTCOMES_AR = {"approved": "صُرف", "partial": "صُرف جزئياً", "denied": "رُفض", "pending": "لم يُبت فيه بعد"}


@dataclass
class Letter:
    en: str
    ar: str
    citations: list[str] = field(default_factory=list)


class _Marks:
    def __init__(self) -> None:
        self.order: list[Evidence] = []
        self.index: dict[str, int] = {}

    def __call__(self, *evidence: Evidence | None) -> str:
        out = []
        for e in evidence:
            if e is None:
                continue
            if e.id not in self.index:
                self.order.append(e)
                self.index[e.id] = len(self.order)
            out.append(f"[{self.index[e.id]}]")
        return "".join(out)


def _quote(text: str) -> str:
    text = " ".join(str(text).split())
    if len(text) <= QUOTE_CHARS:
        return text
    return text[:QUOTE_CHARS].rsplit(" ", 1)[0] + " ..."


def _kind(f: Finding, kind: str) -> list[Evidence]:
    return [e for e in f.evidence if e.kind == kind]


def _reason(denied: DeniedItem) -> tuple[str, str]:
    """The denial's reason as the payer gave it: its code, else its own words. A code we read from the wording is ours,
    not the payer's, so the letter quotes the wording instead (and the verifier finds every token of it)."""
    if denied.code and denied.code_source == "payer":
        return denied.code, denied.code
    if denied.remark:
        quoted = _quote(denied.remark)
        return f"payer's remark: \"{quoted}\"", f"ملاحظة شركة التأمين: «{quoted}»"
    return "no reason code", "دون رمز سبب"


def payer_ar(payer: str) -> str:
    return arabic_name(payer) or payer


def summary_ar(e: Evidence, case: CaseView) -> str:
    """An evidence line in Arabic, from the same values as the English one; the English line when a value is missing."""
    d = e.data
    try:
        if e.kind == "claim":
            refs = "، ".join(d["pa_refs"]) or "لا توجد"
            return (f"المطالبة {case.claim_ref}: الخدمة بتاريخ {d['service_date']}، ورُفعت بتاريخ {d['submitted_on']}، "
                    f"ومراجع الموافقات: {refs}.")
        if e.kind == "approval":
            return (f"الموافقة {d['pa_ref']} للخدمة {d['service_code']}: اعتُمد {d['approved_qty']:g} من "
                    f"{d['requested_qty']:g} بتاريخ {d['decided_on']}، وصالحة حتى {d['valid_until']}.")
        if e.kind == "price":
            until = f" حتى {d['effective_to']}" if d["effective_to"] else ""
            return f"العقد {d['contract']}: سعر {d['service_code']} هو {d['price']:.2f} ريال من {d['effective_from']}{until}."
        if e.kind == "clause":
            return f"البند {d['ref']} من العقد {d['contract']}: {d['text_ar'] or d['text_en']}"
        if e.kind == "setting":
            return f"{payer_ar(d['payer'])}، {SETTINGS_AR.get(d['key'], d['key'].replace('_', ' '))}: {d['value']}."
        if e.kind == "policy":
            return (f"تغطية المستفيد لدى {payer_ar(case.payer)} من {d['start']} إلى {d['end']} "
                    f"(الفئة {d['class'] or 'غير محددة'}).")
        if e.kind == "item":
            paid = f" {d['paid']:.2f} ريال" if d["outcome"] in ("approved", "partial") else ""
            return (f"المطالبة {d['claim_ref']} البند {d['seq']}: {d['service_code']} بتاريخ {d['service_date']}، المبلغ "
                    f"المفوتر {d['amount']:.2f} ريال (سعر الوحدة {d['unit_price']:.2f} ريال)، "
                    f"{OUTCOMES_AR.get(d['outcome'], d['outcome'])}{paid}.")
        if e.kind == "document":
            name = f"{document_name(d['doc_type'], 'ar')} {d['doc_ref']}"
            return f"{name}، القسم {d['section']}: «{_quote(d['text'])}»" if d.get("section") else f"{name}."
        if e.kind == "regulation":
            return f"{SOURCES_AR.get(d['source'], d['source'])}، {d['ref']}: {d['text_ar'] or d['text']}"
    except (KeyError, TypeError, ValueError):
        pass
    return e.summary


def compose(case: CaseView, entries: list[tuple[DeniedItem, Finding]], extra: list[Evidence] | None = None) -> Letter:
    """One letter for the claim: every sending item with its statements, then attachments and the evidence list."""
    sending = [(d, f) for d, f in entries if f.action in (ACTION_APPEAL, ACTION_ASK_REASON)]
    if not sending:
        return Letter("", "")
    marks = _Marks()
    routes = sorted({f.route for _d, f in sending if f.route})
    en = [f"Claim {case.claim_ref}, {case.payer}. Service date {case.service_date}.",
          "; ".join(ROUTE_TITLES[r][0] for r in routes) + "." if routes else "Request for the reason of a denial.", ""]
    ar = [f"المطالبة {case.claim_ref}، {payer_ar(case.payer)}. تاريخ الخدمة {case.service_date}.",
          "؛ ".join(ROUTE_TITLES[r][1] for r in routes) + "." if routes else "طلب بيان سبب الرفض.", ""]
    for denied, finding in sending:
        item = denied.item
        reason_en, reason_ar = _reason(denied)
        en.append(f"Item {item.seq}: {item.service_code} {item.service_name}, SAR {denied.at_stake:.2f} denied ({reason_en}).")
        ar.append(f"البند {item.seq}: {item.service_code} {item.service_name}، المبلغ المرفوض {denied.at_stake:.2f} ريال "
                  f"({reason_ar}).")
        if finding.action == ACTION_ASK_REASON:
            rule = next((e for e in (extra or []) if e.id.endswith("#98")), None)
            en.append("The denial gives no usable reason. The insurer sends rejected claims with the reasons for rejection "
                      f"{marks(rule)}; please state the reason code for this item.")
            ar.append("لم يتضمن الرفض سبباً واضحاً. وتُرسل شركة التأمين المطالبات المرفوضة مع توضيح أسباب الرفض "
                      f"{marks(rule)}؛ نرجو بيان رمز سبب رفض هذا البند.")
            continue
        s_en, s_ar = _statements(case, denied, finding, marks)
        en += [f"- {x}" for x in s_en]
        ar += [f"- {x}" for x in s_ar]
        en.append(REQUESTS[finding.route][0] if finding.route in REQUESTS else "")
        ar.append(REQUESTS[finding.route][1] if finding.route in REQUESTS else "")
        en.append("")
        ar.append("")
    for e in extra or []:
        if e.id.endswith("#90-13"):
            en.append(f"The supporting documents are provided under article 90(13) of the CHI Executive Regulation {marks(e)}.")
            ar.append(f"تُقدَّم المستندات المؤيدة استناداً إلى المادة 90 فقرة 13 من اللائحة التنفيذية {marks(e)}.")
        elif e.id.endswith("#90-14"):
            en.append(f"Under article 90(14) the insurer reviews the documents and pays complete, accepted claims {marks(e)}.")
            ar.append(f"ووفق المادة 90 فقرة 14 تراجع شركة التأمين المستندات وتلتزم بسداد المطالبات المكتملة والمقبولة {marks(e)}.")
        elif e.id.endswith("#90-15"):
            en.append(f"Without agreement the matter goes to the CHI Conciliation and Settlement Center {marks(e)}.")
            ar.append(f"وعند عدم الاتفاق تُحال المطالبة إلى مركز الصلح والتسويات بمجلس الضمان الصحي {marks(e)}.")
    attachments = sorted({a for _d, f in sending for a in f.attachments})
    if attachments:
        en.append("Attached: " + ", ".join(attachments) + ".")
        ar.append("المرفقات: " + "، ".join(attachments) + ".")
    en += ["", "Evidence:"] + [f"[{i}] {e.summary}" for i, e in enumerate(marks.order, start=1)]
    ar += ["", "الأدلة:"] + [f"[{i}] {summary_ar(e, case)}" for i, e in enumerate(marks.order, start=1)]
    return Letter("\n".join(en).strip(), "\n".join(ar).strip(), [e.id for e in marks.order])


def _statements(case: CaseView, denied: DeniedItem, f: Finding, marks: _Marks) -> tuple[list[str], list[str]]:
    en: list[str] = []
    ar: list[str] = []
    keys = {a.key for a in f.assertions}
    item = denied.item
    approvals = _kind(f, "approval")
    if approvals and keys & {"pa_exists", "pa_valid_on_service_date", "quantity_within_approval"}:
        pa = approvals[0]
        d = pa.data
        en.append(f"Approval {d['pa_ref']} approved {d['approved_qty']:g} unit(s) of {item.service_code} on {d['decided_on']}, "
                  f"valid until {d['valid_until']}, which covers the service date {case.service_date} {marks(pa)}.")
        ar.append(f"الموافقة {d['pa_ref']} اعتمدت {d['approved_qty']:g} وحدة من {item.service_code} بتاريخ {d['decided_on']} "
                  f"وصالحة حتى {d['valid_until']}، وتشمل تاريخ الخدمة {case.service_date} {marks(pa)}.")
        if "pa_on_claim" in keys:
            en.append(f"The original claim already referenced approval {d['pa_ref']} {marks(case.evidence)}.")
            ar.append(f"وقد أشارت المطالبة الأصلية إلى الموافقة {d['pa_ref']} {marks(case.evidence)}.")
    if "emergency_case" in keys:
        docs = _kind(f, "document")
        rules = _kind(f, "regulation") + _kind(f, "clause")
        if docs:  # named after the document the emergency was read in, which is not always a triage note
            kind = docs[0].data.get("doc_type", "")
            en.append(f"The {document_name(kind)} states: \"{_quote(docs[0].data['text'])}\" {marks(docs[0])}.")
            ar.append(f"يوثق {document_name(kind, 'ar')}: «{_quote(docs[0].data['text'])}» {marks(docs[0])}.")
        en.append(f"Emergency cases are treated immediately without referring to the insurer {marks(*rules)}.")
        ar.append(f"وتُقدَّم الخدمة للحالات الطارئة فوراً دون الرجوع إلى شركة التأمين {marks(*rules)}.")
    if "billed_at_contract_price" in keys:
        prices = _kind(f, "price")
        clauses = _kind(f, "clause")
        history = _kind(f, "item")
        paid = float(item.last["approved_amount"] or 0.0)
        if prices:
            p = prices[0].data
            en.append(f"The contract price of {item.service_code} on {case.service_date} is SAR {p['price']:.2f} "
                      f"{marks(prices[0], *clauses)}; the item was billed at SAR {item.unit_price:.2f} per unit and SAR "
                      f"{paid:.2f} was paid for {item.quantity:g} unit(s).")
            ar.append(f"سعر {item.service_code} في العقد بتاريخ {case.service_date} هو {p['price']:.2f} ريال "
                      f"{marks(prices[0], *clauses)}؛ وقد فوتر البند بسعر {item.unit_price:.2f} ريال للوحدة وصُرف منه "
                      f"{paid:.2f} ريال عن {item.quantity:g} وحدة.")
        for h in history:
            en.append(f"{case.payer} paid the same service at SAR {h.data['unit_price']:.2f} per unit on claim "
                      f"{h.data['claim_ref']} ({h.data['service_date']}) {marks(h)}.")
            ar.append(f"وقد صرفت {payer_ar(case.payer)} الخدمة نفسها بسعر {h.data['unit_price']:.2f} ريال للوحدة في المطالبة "
                      f"{h.data['claim_ref']} بتاريخ {h.data['service_date']} {marks(h)}.")
    if "member_covered_on_service_date" in keys:
        policy = _kind(f, "policy")[0]
        en.append(f"The member's coverage with {case.payer} ran from {policy.data['start']} to {policy.data['end']} "
                  f"{marks(policy)}, which includes the service date {case.service_date}.")
        ar.append(f"كانت تغطية المستفيد لدى {payer_ar(case.payer)} سارية من {policy.data['start']} إلى {policy.data['end']} "
                  f"{marks(policy)}، وتشمل تاريخ الخدمة {case.service_date}.")
    if "submitted_within_window" in keys:
        sources = [e for e in f.evidence if e.kind in ("clause", "setting", "regulation")]
        en.append(f"The service was on {case.service_date} and the claim was submitted on {case.submitted_on} "
                  f"{marks(case.evidence)}, within the submission window {marks(*sources)}.")
        ar.append(f"قُدمت الخدمة بتاريخ {case.service_date} ورُفعت المطالبة بتاريخ {case.submitted_on} {marks(case.evidence)}، "
                  f"ضمن مدة رفع المطالبات {marks(*sources)}.")
    if "services_distinct" in keys:
        this, other = _kind(f, "item")[:2]
        en.append(f"This item was performed on {this.data['service_date']} {marks(this)}; the item it is said to duplicate, "
                  f"claim {other.data['claim_ref']} item {other.data['seq']}, was performed on {other.data['service_date']} "
                  f"{marks(other)}. They are separate services.")
        ar.append(f"أُجري هذا البند بتاريخ {this.data['service_date']} {marks(this)}، أما البند الذي اعتُبر مكرراً، المطالبة "
                  f"{other.data['claim_ref']} البند {other.data['seq']}، فأُجري بتاريخ {other.data['service_date']} "
                  f"{marks(other)}؛ فهما خدمتان منفصلتان.")
    if "new_condition" in keys:
        now, earlier = _kind(f, "document")[:2]
        en.append(f"This visit was for a new complaint: \"{_quote(now.data['text'])}\" {marks(now)}; the earlier visit "
                  f"was for \"{_quote(earlier.data['text'])}\" {marks(earlier)}.")
        ar.append(f"كانت هذه الزيارة لشكوى جديدة: «{_quote(now.data['text'])}» {marks(now)}، بينما كانت الزيارة السابقة لـ "
                  f"«{_quote(earlier.data['text'])}» {marks(earlier)}.")
    if "service_covered" in keys:
        clauses = _kind(f, "clause")
        history = _kind(f, "item")
        if clauses:
            schedule = clauses[0]
            en.append(f"{item.service_code} is not among the services excluded in clause {schedule.data['ref']} of contract "
                      f"{schedule.data['contract']} {marks(*clauses)}; every other service is a covered benefit.")
            ar.append(f"الخدمة {item.service_code} ليست ضمن الخدمات المستثناة في البند {schedule.data['ref']} من العقد "
                      f"{schedule.data['contract']} {marks(*clauses)}، وتُعد بقية الخدمات منافع مغطاة.")
        for h in history:
            en.append(f"{case.payer} paid {item.service_code} on claim {h.data['claim_ref']} ({h.data['service_date']}) {marks(h)}.")
            ar.append(f"وقد صرفت {payer_ar(case.payer)} الخدمة {item.service_code} في المطالبة {h.data['claim_ref']} بتاريخ "
                      f"{h.data['service_date']} {marks(h)}.")
    if "document_available" in keys:
        for doc in _kind(f, "document"):
            en.append(f"The requested document {doc.data['doc_ref']} ({document_name(doc.data['doc_type'])}) is attached "
                      f"{marks(doc)}.")
            ar.append(f"المستند المطلوب {doc.data['doc_ref']} ({document_name(doc.data['doc_type'], 'ar')}) مرفق {marks(doc)}.")
    if "necessity_documented" in keys:
        quoted: set[str] = set()
        for sec in _kind(f, "document"):
            quote = _quote(sec.data.get("quote") or sec.data["text"])
            if quote in quoted:  # one sentence that answers two criteria is quoted once
                continue
            quoted.add(quote)
            en.append(f"The record documents the indication: \"{quote}\" {marks(sec)}.")
            ar.append(f"يوثق الملف الطبي المبرر الطبي: «{quote}» {marks(sec)}.")
    return en, ar
