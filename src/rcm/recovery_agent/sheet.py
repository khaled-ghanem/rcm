"""The action sheet: what the biller does in NPHIES, or outside it, for each route of a package, in NPHIES terms.

A letter tells the payer why; the biller still has to know what to key. NPHIES claims are immutable. The IG's claim
use case (portal.nphies.sa/ig/usecase-claims.html, "Resubmitting Claims"): a partially approved or rejected claim is
resubmitted as a NEW claim that points at the original one (`Claim.related`: the original claim, relationship "prior")
and carries all its services, the approved ones too ("re-evaluation of the full set of services"), with the supporting
information as `supportingInfo` attachments. When the claim's own content must change (an approval number in
`Claim.insurance.preAuthRef`, a code), the same page asks for a cancel-request of the original first. A payer's request for information (a CommunicationRequest) is answered with a
Communication whose payload carries the documents. A dispute under the provider agreement and a referral to the CHI
Conciliation and Settlement Center are outside NPHIES: there the letter is what is sent.

Every value on the sheet comes from the package (its routes, corrections and attachments) and the claim; nothing is
added. Each line is in English and Arabic.
"""

from __future__ import annotations

from typing import Any

from rcm.localize.glossary import document_name
from rcm.recovery_agent.intake import DeniedItem
from rcm.recovery_agent.playbooks import Finding
from rcm.recovery_agent.tools import CaseView
from rcm.recovery_agent.types import ACTION_APPEAL, ACTION_ASK_REASON, ROUTE_SETTLEMENT
from rcm.world.mechanisms import ROUTE_CORRECTED, ROUTE_DISPUTE, ROUTE_INFORMATION, ROUTE_JUSTIFIED

RESUBMIT, COMMUNICATION, DISPUTE, SETTLEMENT, ASK_REASON = (
    "resubmission", "communication", "dispute", "settlement", "ask_reason")
TITLES = {
    RESUBMIT: ("New claim in NPHIES, linked to the original", "مطالبة جديدة في نفيس مرتبطة بالمطالبة الأصلية"),
    COMMUNICATION: ("Information submission in NPHIES (Communication)", "تقديم معلومات في نفيس (Communication)"),
    DISPUTE: ("Dispute to the payer, outside NPHIES", "اعتراض لدى شركة التأمين خارج نفيس"),
    SETTLEMENT: ("Referral to the CHI Conciliation and Settlement Center, outside NPHIES",
                 "إحالة إلى مركز الصلح والتسويات بمجلس الضمان الصحي، خارج نفيس"),
    ASK_REASON: ("Ask the payer for the denial reason", "طلب سبب الرفض من شركة التأمين"),
}


def _line(en: str, ar: str) -> dict:
    return {"en": en, "ar": ar}


def _items(case: CaseView, seqs: list[int]) -> list[dict]:
    out = []
    for seq in seqs:
        item = case.item(seq)
        name = f"{item.service_code} {item.service_name}".strip()
        out.append(_line(f"Item {seq}: {name}.", f"البند {seq}: {name}."))
    return out


def _attachments(refs: list[str], kinds: dict[str, str], where_en: str, where_ar: str) -> list[dict]:
    out = []
    for ref in refs:
        kind = kinds.get(ref)
        en = f"{where_en}: {ref}" + (f" ({document_name(kind)})" if kind else "") + "."
        ar = f"{where_ar}: {ref}" + (f" ({document_name(kind, 'ar')})" if kind else "") + "."
        out.append(_line(en, ar))
    return out


def action_sheet(case: CaseView, entries: list[tuple[DeniedItem, Finding]]) -> list[dict[str, Any]]:
    """One step per kind of sending: {kind, title_en, title_ar, items, lines: [{en, ar}]}; empty when nothing is sent."""
    kinds = {d.doc_ref: d.doc_type for d in case.documents}
    for _d, f in entries:
        kinds.update({e.data["doc_ref"]: e.data["doc_type"] for e in f.evidence if e.kind == "document" and "doc_ref" in e.data})
    by_route: dict[str, list[tuple[DeniedItem, Finding]]] = {}
    for d, f in entries:
        if f.action == ACTION_APPEAL and f.route:
            by_route.setdefault(f.route, []).append((d, f))
        elif f.action == ACTION_ASK_REASON:
            by_route.setdefault(ASK_REASON, []).append((d, f))
    steps: list[dict[str, Any]] = []
    resubmit = by_route.get(ROUTE_CORRECTED, []) + by_route.get(ROUTE_JUSTIFIED, [])
    if resubmit:
        seqs = [d.item.seq for d, _f in resubmit]
        refs = list(dict.fromkeys(r for _d, f in resubmit for r in f.corrections.get("pa_refs", [])))
        docs = list(dict.fromkeys(a for _d, f in resubmit for a in f.attachments))
        lines = [_line(f"Claim.related: claim {case.claim_ref}, relationship \"prior\". The new claim carries all "
                       f"{len(case.items)} services of the original, the approved ones too: NPHIES re-evaluates the full set.",
                       f"Claim.related: المطالبة {case.claim_ref} بعلاقة «prior». تحمل المطالبة الجديدة كل خدمات الأصلية "
                       f"({len(case.items)}) بما فيها الموافق عليها: تعيد نفيس تقييمها كلها.")]
        if by_route.get(ROUTE_CORRECTED):
            lines.append(_line(f"The claim's content changes, so first send a cancel-request for claim {case.claim_ref} "
                               "(Task.focus = its identifier), then the new claim.",
                               f"محتوى المطالبة يتغير: أرسل أولًا طلب إلغاء (cancel-request) للمطالبة {case.claim_ref} "
                               "(Task.focus = معرّفها)، ثم المطالبة الجديدة."))
        if refs:
            lines.append(_line(f"Claim.insurance.preAuthRef: add {', '.join(refs)}.",
                               f"Claim.insurance.preAuthRef: أضف {'، '.join(refs)}."))
        lines.append(_line("Contested:", "البنود محل الاعتراض:"))
        lines += _items(case, seqs)
        lines += _attachments(docs, kinds, "supportingInfo (attachment)", "supportingInfo (مرفق)")
        if by_route.get(ROUTE_JUSTIFIED):
            lines.append(_line("supportingInfo: the justification, as the letter states it, with its evidence numbers.",
                               "supportingInfo: المبرر كما يرد في الخطاب، مع أرقام أدلته."))
        steps.append({"kind": RESUBMIT, "items": seqs, "lines": lines})
    if ROUTE_INFORMATION in by_route:
        group = by_route[ROUTE_INFORMATION]
        seqs = [d.item.seq for d, _f in group]
        lines = [_line(f"Answer the payer's request (CommunicationRequest) about claim {case.claim_ref} with a "
                       "Communication.", f"أجب طلب شركة التأمين (CommunicationRequest) بشأن المطالبة {case.claim_ref} "
                       "عبر Communication.")]
        for d, _f in group:
            if d.info_request:
                lines.append(_line(f"The payer asked: \"{d.info_request}\"", f"طلبت شركة التأمين: «{d.info_request}»"))
        lines += _items(case, seqs)
        docs = list(dict.fromkeys(a for _d, f in group for a in f.attachments))
        lines += _attachments(docs, kinds, "Communication.payload (attachment)", "Communication.payload (مرفق)")
        steps.append({"kind": COMMUNICATION, "items": seqs, "lines": lines})
    for route, kind, en, ar in (
            (ROUTE_DISPUTE, DISPUTE, "Send the letter through the payer's dispute channel under the provider agreement "
             "and keep its acknowledgement.", "أرسل الخطاب عبر قناة الاعتراضات لدى شركة التأمين بموجب اتفاقية تقديم الخدمة "
             "واحتفظ بما يثبت الاستلام."),
            (ROUTE_SETTLEMENT, SETTLEMENT, "File the letter with the Conciliation and Settlement Center, with the "
             "earlier rounds of this claim.", "قدّم الخطاب إلى مركز الصلح والتسويات مع الجولات السابقة لهذه المطالبة."),
            (ASK_REASON, ASK_REASON, "Send the letter asking for the reason code (CHI Executive Regulation art. 98); "
             "a reason is needed before anything else can be argued.", "أرسل الخطاب طالبًا رمز سبب الرفض (المادة 98 من "
             "اللائحة التنفيذية)؛ لا يمكن الاعتراض قبل معرفة السبب.")):
        if route in by_route:
            seqs = [d.item.seq for d, _f in by_route[route]]
            steps.append({"kind": kind, "items": seqs, "lines": [_line(en, ar)] + _items(case, seqs)})
    for step in steps:
        step["title_en"], step["title_ar"] = TITLES[step["kind"]]
    return steps
