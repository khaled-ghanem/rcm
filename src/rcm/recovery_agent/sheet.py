"""The action sheet: what the biller does in NPHIES, or outside it, for each route of a package, in NPHIES terms.

A letter tells the payer why; the biller still has to know what to key. NPHIES claims are immutable, and the NPHIES
"Claim Re-submission" guide (portal.nphies.sa/ig/Claim%20Re-submission%20Guide.pdf, February 2024) gives two paths:

* an appeal of a rejected or partly approved service with supporting information (a medical justification, an
  attachment): a **Communication with reasonCode "re-adjudication"** about the claim, the justification as
  `payload.contentString` and the papers as `payload.contentAttachment`, naming the item; the payer reissues the
  ClaimResponse (reissue-reason "adjudication") or answers with a CommunicationRequest giving its reason. The guide links
  each payload to its item with a "ClaimItemSequence" extension that the published IG package (nphies-fs 1.0.0) does not
  define, so the sheet names the item in the text and leaves the extension to the provider's integration;
* a claim sent with wrong information (an approval number missing from `Claim.insurance.preAuthRef`, a code): a
  **cancel request with reasonCode WI**, then a new claim with the correct information. The IG's claim use case
  (portal.nphies.sa/ig/usecase-claims.html) has the new claim point at the original (`Claim.related`, relationship
  "prior") and carry all its services, the approved ones too.

**Never a cancel of a claim the payer paid part of.** The IG's cancel use case (usecase-cancel.html): an insurer that
already processed the claim "SHALL reverse the effect of the adjudication ... including ... the usage of funds"; the
guide's own example of a partial approval (two services approved, one rejected) is answered by a Communication for the
rejected service. So when any item of the claim was paid, the correction (the approval number, the coder's fix) goes
in a re-adjudication Communication for the unpaid item, and the sheet says not to cancel. A message NPHIES itself
refused (a numeric error code) was never adjudicated: the field is corrected and the claim sent again, no cancel.

A payer's request for information (a CommunicationRequest) is answered with a Communication based on that request
(`basedOn`, as the IG's example Communication has it; its Information Submission page puts the request in `about`) and
about the claim, whose payload carries the documents. A dispute under the provider agreement and a referral to the CHI
Conciliation and Settlement Center are outside NPHIES: there the letter is what is sent.

Every value on the sheet comes from the package (its routes, corrections and attachments) and the claim; nothing is
added. Each line is in English and Arabic.
"""

from __future__ import annotations

from typing import Any

from rcm.explain.nphies import error_name
from rcm.localize.glossary import document_name
from rcm.recovery_agent.intake import DeniedItem
from rcm.recovery_agent.playbooks import Finding
from rcm.recovery_agent.tools import CaseView
from rcm.recovery_agent.types import ACTION_APPEAL, ACTION_ASK_REASON, ACTION_CORRECT, ROUTE_SETTLEMENT
from rcm.world.mechanisms import ROUTE_CORRECTED, ROUTE_DISPUTE, ROUTE_INFORMATION, ROUTE_JUSTIFIED

RESUBMIT, RE_ADJUDICATION, COMMUNICATION, DISPUTE, SETTLEMENT, ASK_REASON, FIX_RESEND = (
    "resubmission", "re_adjudication", "communication", "dispute", "settlement", "ask_reason", "fix_resend")
TITLES = {
    FIX_RESEND: ("Correct the field NPHIES refused and send the claim again", "تصحيح الحقل الذي رفضته نفيس وإعادة إرسال المطالبة"),
    RESUBMIT: ("Cancel the claim and send a corrected one in NPHIES", "إلغاء المطالبة وإرسال مطالبة مصححة في نفيس"),
    RE_ADJUDICATION: ("Re-adjudication request in NPHIES (Communication)", "طلب إعادة تقييم في نفيس (Communication)"),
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


def _coder(group: list[tuple[DeniedItem, Finding]]) -> list[dict]:
    """The coder's correction of each item, in the finding's own words."""
    return [_line(f"Correction, item {d.item.seq}: {t['text']}", f"التصحيح، البند {d.item.seq}: {t['text_ar']}")
            for d, f in group if f.action == ACTION_CORRECT for t in f.tasks[:1]]


def action_sheet(case: CaseView, entries: list[tuple[DeniedItem, Finding]]) -> list[dict[str, Any]]:
    """One step per kind of sending: {kind, title_en, title_ar, items, lines: [{en, ar}]}; empty when nothing is sent."""
    kinds = {d.doc_ref: d.doc_type for d in case.documents}
    for _d, f in entries:
        kinds.update({e.data["doc_ref"]: e.data["doc_type"] for e in f.evidence if e.kind == "document" and "doc_ref" in e.data})
    paid = case.paid_items
    by_route: dict[str, list[tuple[DeniedItem, Finding]]] = {}
    fixes: list[tuple[DeniedItem, Finding]] = []
    for d, f in entries:
        if f.action == ACTION_CORRECT and f.corrections.get("kind") == "fix_resend":
            fixes.append((d, f))
        elif f.action in (ACTION_APPEAL, ACTION_CORRECT) and f.route:
            route = ROUTE_JUSTIFIED if f.route == ROUTE_CORRECTED and paid else f.route  # never cancel a paid claim
            by_route.setdefault(route, []).append((d, f))
        elif f.action == ACTION_ASK_REASON:
            by_route.setdefault(ASK_REASON, []).append((d, f))
    steps: list[dict[str, Any]] = []
    if fixes:
        seqs = [d.item.seq for d, _f in fixes]
        names = "; ".join(f"{c} {error_name(c)}" for c in dict.fromkeys(c for _d, f in fixes
                                                                         for c in f.corrections.get("errors", [])))
        lines = [_line(f"NPHIES refused claim {case.claim_ref} before the payer read it ({names}). Correct that field and "
                       "send the claim again; it was never adjudicated, so no cancel request is needed.",
                       f"رفضت نفيس المطالبة {case.claim_ref} قبل أن تصل إلى شركة التأمين ({names}). صحّح هذا الحقل وأعد "
                       "إرسال المطالبة؛ لم تُقيَّم أصلًا، فلا حاجة لطلب إلغاء.")]
        steps.append({"kind": FIX_RESEND, "items": seqs, "lines": lines + _items(case, seqs)})
    if ROUTE_CORRECTED in by_route:
        group = by_route[ROUTE_CORRECTED]
        seqs = [d.item.seq for d, _f in group]
        refs = list(dict.fromkeys(r for _d, f in group for r in f.corrections.get("pa_refs", [])))
        docs = list(dict.fromkeys(a for _d, f in group for a in f.attachments))
        lines = [_line(f"Cancel request for claim {case.claim_ref} with reasonCode WI (wrong information); Task.focus = "
                       "its identifier.",
                       f"طلب إلغاء للمطالبة {case.claim_ref} بالسبب WI (معلومة خاطئة)؛ Task.focus = معرّفها."),
                 _line(f"Then a new claim with the correct information. Claim.related: claim {case.claim_ref}, relationship "
                       f"\"prior\"; it carries all {len(case.items)} services of the original, the approved ones too.",
                       f"ثم مطالبة جديدة بالمعلومات الصحيحة. Claim.related: المطالبة {case.claim_ref} بعلاقة «prior»؛ وتحمل "
                       f"كل خدمات الأصلية ({len(case.items)}) بما فيها الموافق عليها.")]
        if refs:
            lines.append(_line(f"Claim.insurance.preAuthRef: add {', '.join(refs)}.",
                               f"Claim.insurance.preAuthRef: أضف {'، '.join(refs)}."))
        lines.append(_line("Corrected:", "البنود المصححة:"))
        lines += _items(case, seqs)
        lines += _coder(group)
        lines += _attachments(docs, kinds, "supportingInfo (attachment)", "supportingInfo (مرفق)")
        steps.append({"kind": RESUBMIT, "items": seqs, "lines": lines})
    if ROUTE_JUSTIFIED in by_route:
        group = by_route[ROUTE_JUSTIFIED]
        seqs = [d.item.seq for d, _f in group]
        docs = list(dict.fromkeys(a for _d, f in group for a in f.attachments))
        refs = list(dict.fromkeys(r for _d, f in group for r in f.corrections.get("pa_refs", [])))
        corrects = paid and (refs or any(f.action == ACTION_CORRECT for _d, f in group))
        lines = []
        if corrects:
            items = ", ".join(str(s) for s in paid)
            lines.append(_line(f"Do not cancel claim {case.claim_ref}: the payer approved item(s) {items}, and a cancel reverses "
                               "that adjudication. The correction goes in this Communication for the denied item only. Acceptance does not confirm cash collection.",
                               f"لا تُلغِ المطالبة {case.claim_ref}: قبلت شركة التأمين البند(ين) {items}، والإلغاء يعكس قرار "
                               "التقييم. يُرسل التصحيح في رسالة Communication للبند المرفوض فقط. القبول لا يؤكد التحصيل النقدي."))
        lines += [_line(f"Communication.reasonCode: re-adjudication; Communication.about: claim {case.claim_ref} (its "
                        "identifier).",
                        f"Communication.reasonCode: re-adjudication؛ Communication.about: المطالبة {case.claim_ref} (معرّفها)."),
                  _line("Communication.payload.contentString: the justification, as the letter states it, with its evidence "
                        "numbers.",
                        "Communication.payload.contentString: المبرر كما يرد في الخطاب، مع أرقام أدلته.")]
        if refs and corrects:
            lines.append(_line(f"State approval {', '.join(refs)} in it and attach the approval notice.",
                               f"اذكر فيها الموافقة {'، '.join(refs)} وأرفق إشعار الموافقة."))
        lines.append(_line("Contested:", "البنود محل الاعتراض:"))
        lines += _items(case, seqs)
        lines += _coder(group)
        lines += _attachments(docs, kinds, "Communication.payload.contentAttachment",
                              "Communication.payload.contentAttachment")
        lines.append(_line("Name the item in each payload: the guide's ClaimItemSequence extension is not in the published "
                           "IG package, so the item number is written in the text; your NPHIES integration adds the "
                           "extension if it supports it.",
                           "اذكر البند في كل محتوى: امتداد ClaimItemSequence الوارد في الدليل غير موجود في حزمة الدليل "
                           "المنشورة، لذا يُكتب رقم البند في النص؛ ويضيف تكامل نفيس لديكم الامتداد إن كان يدعمه."))
        lines.append(_line("The payer answers with a reissued ClaimResponse (reissue-reason \"adjudication\") or a "
                           "CommunicationRequest giving its reason.",
                           "ترد شركة التأمين بإعادة إصدار ClaimResponse (reissue-reason «adjudication») أو بطلب "
                           "CommunicationRequest يذكر سببها."))
        steps.append({"kind": RE_ADJUDICATION, "items": seqs, "lines": lines})
    if ROUTE_INFORMATION in by_route:
        group = by_route[ROUTE_INFORMATION]
        seqs = [d.item.seq for d, _f in group]
        lines = [_line(f"Answer the payer's request (CommunicationRequest) about claim {case.claim_ref} with a "
                       "Communication: Communication.basedOn = that CommunicationRequest, Communication.about = the claim.",
                       f"أجب طلب شركة التأمين (CommunicationRequest) بشأن المطالبة {case.claim_ref} عبر Communication: "
                       "Communication.basedOn = ذلك الطلب، وCommunication.about = المطالبة.")]
        for d, _f in group:
            if d.info_request:
                lines.append(_line(f"The payer asked: \"{d.info_request}\"", f"طلبت شركة التأمين: «{d.info_request}»"))
        if any(d.item.decisions and not d.item.last.get("info_request") for d, _f in group):
            lines.append(_line("The request came in the payer's remark, not as a CommunicationRequest on file: put the request's "
                               "identifier in basedOn if your NPHIES inbox has it; otherwise answer it in the payer's portal "
                               "or as a re-adjudication Communication quoting the remark.",
                               "جاء الطلب في ملاحظة شركة التأمين وليس كرسالة CommunicationRequest مسجلة: ضع معرّف الطلب في "
                               "basedOn إن كان في صندوق نفيس لديكم، وإلا فأجب عنه في بوابة شركة التأمين أو برسالة "
                               "Communication لإعادة التقييم تقتبس الملاحظة."))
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
