"""The two-stage intake (docs/services/recovery.md): every denied line sorted the way a denial specialist sorts it, then
the one paper a line needs read when a person uploads it.

Stage 1 runs the agent's own investigation (the playbooks over the claim, its approvals, coverage, contract and
history) on every denied item and puts each in one bucket:

* **ready**: a reply can be drafted from the available evidence, or the payer is asked for its reason. Proposed
  coding/field corrections and unresolved clinical judgements stay in review until a qualified person checks them;
* **document**: one named paper answers it (rcm.recovery_agent.router): from the clinicians (a note, a report, an
  addendum), the approval notice, or the contract for the administrator;
* **close**: the denial is right (a true duplicate, filed late, not covered, the approval expired ...): no time is spent
  on it and the team where it started is named, for prevention;
* **review**: a reason no playbook covers yet; a person decides.

Stage 2 (`TriageService.evaluate`) reads the paper (rcm.recovery_agent.sufficiency): enough -> the justification and the
NPHIES Communication (reasonCode re-adjudication); not enough -> a documentation query to the treating doctor. For a real
organization the paper's text (encrypted) and the outcome are kept, so the line moves to "ready" and the agent's package
cites the paper; for a synthetic tenant nothing is kept and no model reads the paper.
"""

from __future__ import annotations

import io
import re
import time
from collections import OrderedDict
from collections.abc import Callable
from contextlib import suppress
from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path
from threading import Lock
from typing import Any

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from rcm.admin import branches
from rcm.advice.llm import LlmClient
from rcm.batch import storage
from rcm.batch.excel import sanitize_cell
from rcm.config import get_settings
from rcm.db.models import AuditLog, Tenant
from rcm.db.world_models import (
    ORIGIN_UPLOADED,
    ApprovalLink,
    BenefitTable,
    Claim,
    ClaimDecision,
    ClaimDocument,
    Clinician,
    ClinicianLink,
    Contract,
    ContractClause,
    ContractPrice,
    Member,
    PayerSetting,
    PriorAuthorization,
    RecoveryLineState,
    RecoveryPackage,
    RecoveryResolution,
)
from rcm.explain.nphies import error_name, is_error_code, reason_name
from rcm.localize.glossary import arabic_name
from rcm.logging import get_logger
from rcm.platform.clinical_text import bind
from rcm.platform.sandbox import is_sandbox
from rcm.recovery_agent import (
    benefits,
    bulk,
    cards,
    extract,
    outcomes,
    pharmacy,
    phi,
    priority,
    reviewer,
    router,
    sufficiency,
)
from rcm.recovery_agent import days as stay
from rcm.recovery_agent.deadlines import for_item, today
from rcm.recovery_agent.intake import DeniedItem, denied_items
from rcm.recovery_agent.playbooks import CODING, Finding, Investigator
from rcm.recovery_agent.tools import CaseView, DocView, ItemView, Toolbox
from rcm.recovery_agent.types import (
    ACTION_APPEAL,
    ACTION_ASK_REASON,
    ACTION_CLINICIAN,
    ACTION_CORRECT,
    ACTION_KNOWLEDGE,
    ACTION_NOT_RECOVERABLE,
    ROUTE_SETTLEMENT,
    TASK_EMERGENCY_CARE,
)
from rcm.recovery_agent.workflow import sent_items
from rcm.world.mechanisms import ROUTE_CORRECTED, ROUTE_DISPUTE, ROUTE_INFORMATION, ROUTE_JUSTIFIED
from rcm.world.official import PAYER_REVIEW_DAYS, SOURCE_EXEC

log = get_logger(__name__)
READY, DOCUMENT, CLOSE, REVIEW = "ready", "document", "close", "review"
BUCKETS = (READY, DOCUMENT, CLOSE, REVIEW)
RE_ADJUDICATION, CANCEL_REISSUE, INFORMATION, DISPUTE, SETTLEMENT, ASK_REASON, FIX_RESEND, NO_SUBMISSION = (
    "re_adjudication", "cancel_reissue", "information_submission", "dispute", "settlement", "ask_reason", "fix_resend",
    "none")
PATIENT_COLLECTION = "patient_collection"  # the payer will never pay (a limit exhausted): the patient's share
PATHWAYS = (RE_ADJUDICATION, CANCEL_REISSUE, INFORMATION, DISPUTE, SETTLEMENT, ASK_REASON, FIX_RESEND, NO_SUBMISSION,
            PATIENT_COLLECTION)
# the two queues (change plan C22): the rejections & coding specialist works everything but the clinical lines, which
# go to the claims physician (medical necessity and missing clinical documentation)
SPECIALIST, PHYSICIAN = "specialist", "physician"
QUEUES = (SPECIALIST, PHYSICIAN)
CLINICAL_FAMILIES = ("MN", "SE")
# what a queue shows: the open lines by what they need, the write-off basket, patient accounts, and what was decided
VIEWS = ("ready", "document", "writeoff", "patient", "review", "done")
WRITTEN_OFF = "written_off"
STATES = (WRITTEN_OFF, PATIENT_COLLECTION)
SMALL_SAR = 150.0  # under this a line is a "small line", worked in batch (an organization may change it)
ROUTE_PATHWAY = {ROUTE_CORRECTED: CANCEL_REISSUE, ROUTE_JUSTIFIED: RE_ADJUDICATION, ROUTE_INFORMATION: INFORMATION,
                 ROUTE_DISPUTE: DISPUTE, ROUTE_SETTLEMENT: SETTLEMENT}
APPROVAL_CODES = ("BE-1-4", "BE-1-5", "AD-2-6")
OWNERS = ("registration", "approvals", "coding", "documentation", "billing", "coverage", "integration", "payer", "other")
OWNER_BY_CODE = {"BE-1-4": "approvals", "BE-1-5": "approvals", "AD-2-6": "approvals", "BE-1-3": "billing",
                 "BE-1-6": "billing", "AD-2-5": "billing", "AD-2-4": "billing", "CV-2-1": "registration",
                 "AD-2-3": "registration", "SE-1-7": "coding", "CV-1-3": "coding", "CV-1-8": "registration",
                 "CV-1-1": "registration"}
OWNER_BY_FAMILY = {"MN": "documentation", "SE": "documentation", "CV": "coverage", "AD": "billing", "BE": "billing"}
CACHE_SIZE = 32  # triages kept (tenant x branches x revision)
CACHE_TTL_SECONDS = 15  # bound in-place edits and time-based urgency even when aggregate row IDs do not change
# a large work list takes long to sort: it is kept for this many times what it took, so a page is not rebuilt at every
# click (a change to the claims, answers, papers or packages still rebuilds it at once: the revision is the key)
CACHE_TTL_FACTOR, CACHE_TTL_MAX_SECONDS = 20, 600
REFERENCE = re.compile(r"(?=[A-Z0-9\-_/]*\d)[A-Z0-9][A-Z0-9\-_/]{3,}")  # an approval reference: has a digit
SHEET_COLUMNS = ("claim", "item", "payer", "service", "code", "meaning", "amount", "expected", "deadline", "queue",
                 "bucket", "pathway", "action", "paper", "why", "look_for", "owner", "status")
HEADERS = {
    "en": {"claim": "Claim", "item": "Item", "payer": "Payer", "service": "Service", "code": "Denial code",
           "meaning": "Meaning", "amount": "Denied (SAR)", "deadline": "Answer by", "bucket": "Bucket",
           "expected": "Likely back (SAR)", "queue": "Queue",
           "pathway": "NPHIES pathway", "action": "What to do", "paper": "Paper to upload", "why": "Why this paper",
           "look_for": "What the agent looks for in it", "owner": "Where it started", "status": "After the paper",
           "text_en": "English", "text_ar": "Arabic"},
    "ar": {"claim": "المطالبة", "item": "البند", "payer": "شركة التأمين", "service": "الخدمة", "code": "رمز الرفض",
           "meaning": "المعنى", "amount": "المرفوض (ريال)", "deadline": "آخر موعد للرد", "bucket": "السلة",
           "expected": "المتوقع استرداده (ريال)", "queue": "الطابور",
           "pathway": "مسار نفيس", "action": "الإجراء", "paper": "المستند المطلوب", "why": "سبب طلبه",
           "look_for": "ما يبحث عنه الوكيل فيه", "owner": "مصدر المشكلة", "status": "بعد رفع المستند",
           "text_en": "بالإنجليزية", "text_ar": "بالعربية"},
}
WORDS: dict[str, dict[str, Any]] = {
    "en": {"bucket": {READY: "Ready, no paper needed", DOCUMENT: "Needs one paper", CLOSE: "Close", REVIEW: "Review"},
           "pathway": {RE_ADJUDICATION: "Communication: re-adjudication", CANCEL_REISSUE: "Cancel (WI) and a new claim",
                       INFORMATION: "Communication answering the payer's request", DISPUTE: "Dispute under the contract",
                       SETTLEMENT: "CHI Conciliation and Settlement Center", ASK_REASON: "Ask the payer for the reason",
                       FIX_RESEND: "Fix the field and resend", NO_SUBMISSION: "Do not resubmit",
                       PATIENT_COLLECTION: "Patient accounts: collect the patient's share"},
           "queue": {SPECIALIST: "Rejections & coding specialist", PHYSICIAN: "Claims physician"},
           "owner": {"registration": "Registration", "approvals": "Approvals", "coding": "Coding",
                     "documentation": "Documentation", "billing": "Billing", "coverage": "Coverage",
                     "integration": "NPHIES integration", "payer": "Payer", "other": "Other"},
           "status": {"ready": "Justification ready", "cdi": "Query to the doctor"},
           "sheets": ("Triage", "Justifications", "Doctor queries")},
    "ar": {"bucket": {READY: "جاهز دون مستندات", DOCUMENT: "يحتاج مستندًا واحدًا", CLOSE: "إغلاق", REVIEW: "مراجعة"},
           "pathway": {RE_ADJUDICATION: "رسالة Communication لإعادة التقييم", CANCEL_REISSUE: "إلغاء (WI) ومطالبة جديدة",
                       INFORMATION: "رسالة Communication ردًا على طلب شركة التأمين", DISPUTE: "اعتراض بموجب العقد",
                       SETTLEMENT: "مركز الصلح والتسويات", ASK_REASON: "طلب سبب الرفض من شركة التأمين",
                       FIX_RESEND: "تصحيح الحقل وإعادة الإرسال", NO_SUBMISSION: "لا يُعاد التقديم",
                       PATIENT_COLLECTION: "حسابات المرضى: تحصيل حصة المريض"},
           "queue": {SPECIALIST: "أخصائي المرفوضات والترميز", PHYSICIAN: "طبيب التأمين"},
           "owner": {"registration": "التسجيل", "approvals": "الموافقات", "coding": "الترميز", "documentation": "التوثيق",
                     "billing": "الفوترة", "coverage": "التغطية", "integration": "الربط مع نفيس", "payer": "شركة التأمين",
                     "other": "أخرى"},
           "status": {"ready": "التبرير جاهز", "cdi": "استفسار للطبيب"},
           "sheets": ("الفرز", "التبريرات", "استفسارات الأطباء")},
}


class NotDenied(LookupError):
    """The claim is not the tenant's, or the item was not denied."""


class NoPaperNeeded(ValueError):
    """The item does not wait for a paper a person can upload here (it is ready, closed, under review, or it waits for
    the contract, which the administrator uploads)."""


def owner(code: str | None) -> str:
    """Where the denial started (for prevention): the team that owns its cause."""
    if not code:
        return "payer"
    if is_error_code(code):
        return "integration"
    if code in CODING:
        return "coding"
    return OWNER_BY_CODE.get(code) or OWNER_BY_FAMILY.get(code[:2], "other")


def meaning(code: str | None, lang: str) -> str | None:
    if code and is_error_code(code):
        return error_name(code)
    return reason_name(code, lang)


def classify(case: CaseView, d: DeniedItem, f: Finding) -> dict[str, Any]:
    """Bucket, NPHIES pathway, what to do and the paper to ask for (if any) for one denied item and its finding. The
    finding decides (rcm.recovery_agent.playbooks); the triage only names the bucket and the paper, so the list and the
    agent's package always say the same thing."""
    item, code = d.item, d.code
    routes = {**ROUTE_PATHWAY, ROUTE_CORRECTED: RE_ADJUDICATION} if case.paid_items else ROUTE_PATHWAY
    out: dict[str, Any] = {"bucket": REVIEW, "pathway": NO_SUBMISSION, "summary_en": f.note, "summary_ar": f.note_ar,
                           "fix_en": None, "fix_ar": None, "request": None}
    if f.action == ACTION_CORRECT:  # the claim's own information: fixed and sent again, never a letter
        pathway = FIX_RESEND if f.corrections.get("kind") == "fix_resend" else routes.get(
            f.route or "", RE_ADJUDICATION if case.paid_items else CANCEL_REISSUE)
        # A proposed field/coding correction is work for a qualified reviewer, not an already justified reply.
        out.update(bucket=REVIEW, pathway=pathway, fix_en=f.note, fix_ar=f.note_ar)
        return out
    if f.action == ACTION_APPEAL:
        out.update(bucket=READY, pathway=routes.get(f.route or "", RE_ADJUDICATION))
        if any(t.get("kind") in ("review", TASK_EMERGENCY_CARE) for t in f.tasks):
            out["bucket"] = REVIEW
        refs = ", ".join(f.corrections.get("pa_refs", []))
        if f.route == ROUTE_CORRECTED and refs and not case.paid_items:
            out.update(fix_en=f"Cancel claim {case.claim_ref} (reason: wrong information), then send it again with "
                              f"approval number {refs}.",
                       fix_ar=f"ألغِ المطالبة {case.claim_ref} (سبب الإلغاء: معلومة خاطئة)، ثم أرسلها من جديد ومعها "
                              f"رقم الموافقة {router.iso(refs)}.")
        elif refs and (f.corrections.get("no_cancel") or case.paid_items):
            out.update(fix_en=f"Do not cancel claim {case.claim_ref}: the payer paid part of it. Send a re-adjudication "
                              f"Communication for item {item.seq} stating approval {refs}, with the approval notice.",
                       fix_ar=f"لا تُلغِ المطالبة {case.claim_ref}: قبلت شركة التأمين جزءًا منها. أرسل رسالة Communication "
                              f"لإعادة التقييم للبند {item.seq} تذكر الموافقة {refs} مع إشعار الموافقة.")
        return out
    if f.action == ACTION_NOT_RECOVERABLE:
        out.update(bucket=CLOSE, pathway=PATIENT_COLLECTION if f.corrections.get("kind") == PATIENT_COLLECTION
                   else NO_SUBMISSION)
        return out
    pathway = INFORMATION if d.info_request else RE_ADJUDICATION
    if f.corrections.get("confirm_pa"):  # an approval near the date: a person confirms it (C7)
        out.update(bucket=REVIEW, pathway=RE_ADJUDICATION if case.paid_items else CANCEL_REISSUE)
        return out
    if f.action == ACTION_ASK_REASON:
        if router.named_by_payer(d.info_request, d.remark) is not None:  # the words name a paper: send that paper
            request = router.request_for(code, item, case, d.remark, d.info_request)
            out.update(bucket=DOCUMENT, pathway=pathway, request=request,
                       summary_en=request.why_en if request else f.note, summary_ar=request.why_ar if request else f.note_ar)
        else:
            out.update(bucket=READY, pathway=ASK_REASON)
        return out
    if f.action == ACTION_KNOWLEDGE:
        if code in APPROVAL_CODES:  # no approval on file: its notice, then its number (cancel only if nothing was paid)
            request = router.request_for(code, item, case, d.remark, d.info_request, approval_on_file=False)
            out.update(bucket=DOCUMENT, pathway=RE_ADJUDICATION if case.paid_items else CANCEL_REISSUE, request=request)
        else:  # the contract: the administrator uploads it once for every claim of the payer
            out.update(bucket=DOCUMENT, pathway=DISPUTE,
                       request=router.DocRequest("contract", f.note, f.note_ar, ()))
        return out
    request = router.request_for(code, item, case, d.remark, d.info_request)
    if request is not None:  # a clinician task, or a reason no playbook argues that one paper answers
        out.update(bucket=DOCUMENT, pathway=pathway, request=request)
        if f.action != ACTION_CLINICIAN:
            out.update(summary_en=request.why_en, summary_ar=request.why_ar)
    return out


def _deadline(windows: Callable[[str, date], int], case: CaseView, item, waiting: bool) -> date | None:
    """The day the hospital must answer this denial by; none while a sent package waits for the payer."""
    if waiting or not item.decisions:
        return None
    return for_item(windows, case.payer, case.service_date, item.last)["date"]


def queue_of(code: str | None, bucket: str, action: str, tasks: list[dict] | None = None) -> str:
    """The claims physician takes the clinical lines that are still to be argued, and a line whose finding leaves a
    clinical judgement to him (TASK_EMERGENCY_CARE); the specialist everything else."""
    if bucket in (READY, DOCUMENT, REVIEW) and (code or "")[:2] in CLINICAL_FAMILIES and action != ACTION_CORRECT:
        return PHYSICIAN
    if bucket in (READY, DOCUMENT, REVIEW) and any(t.get("kind") == TASK_EMERGENCY_CARE for t in tasks or ()):
        return PHYSICIAN
    return SPECIALIST


def _emergency_guard(case: CaseView, d: DeniedItem, c: dict[str, Any]) -> None:
    """An emergency visit is never written off by a coverage or necessity rule (the change plan's guardrail): a person
    looks at it first."""
    if c["bucket"] == CLOSE and case.encounter_type == "emergency" and (d.code or "")[:2] in ("CV", "MN"):
        c.update(bucket=REVIEW, pathway=NO_SUBMISSION,
                 summary_en=f"Emergency visit: a person reviews it before anything is written off. {c['summary_en']}",
                 summary_ar=f"زيارة طوارئ: يراجعها أحد الموظفين قبل أي شطب. {c['summary_ar']}")


def triage_case(tools: Toolbox, case: CaseView, windows: Callable[[str, date], int],
                resolutions: dict[tuple[str, int], dict], package: dict | None = None,
                states: dict[tuple[str, int], dict] | None = None, small_sar: float = SMALL_SAR,
                queries: dict[tuple[str, int], dict] | None = None,
                tables: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """One row per denied item of the claim; `tables`: the organization's tables of benefits (C20)."""
    investigator = Investigator(tools, case)
    waiting = package is not None and package["status"] == "sent"
    payer_due = (date.fromisoformat(package["sent_on"]) + timedelta(days=PAYER_REVIEW_DAYS)
                 if waiting and package and package.get("sent_on") else None)
    out = []
    pending_reply = bool(package and package["status"] in ("approved", "sent") and any(
        i.seq in package.get("covered_items", []) and i.decisions and i.last["round"] <= package["round"] for i in case.items))
    for d in denied_items(case):
        f = investigator.investigate(d)
        c = classify(case, d, f)
        _emergency_guard(case, d, c)
        item = d.item
        covered = bool(package and item.seq in package.get("covered_items", []))
        answered = bool(package and item.last["round"] > package["round"])
        waiting = bool(package and package["status"] == "sent" and covered and not answered)
        in_followup = pending_reply and covered
        request: router.DocRequest | None = c.pop("request")
        on_file = router.on_file(request, case) if request is not None and request.doc_type != "contract" else []
        resolution = resolutions.get((case.claim_ref, item.seq))
        if resolution is not None and c["bucket"] == DOCUMENT and resolution.get("sufficient") and f.action == ACTION_APPEAL:
            c["bucket"] = READY  # the paper a person uploaded answers the payer: the justification is ready
        out.append({
            "claim_ref": case.claim_ref, "payer": case.payer, "payer_ar": arabic_name(case.payer),
            "encounter_class": router.encounter_class(case), "service_date": case.service_date,
            "item_seq": item.seq, "service_code": item.service_code, "sbs_code": item.sbs_code,
            "service_name": item.service_name, "service_kind": router.service_kind(item),
            "code": d.code, "code_source": d.code_source, "meaning_en": meaning(d.code, "en"),
            "meaning_ar": meaning(d.code, "ar"), "payer_note": d.remark or None, "info_request": d.info_request,
            "at_stake": d.at_stake, **c, "action": f.action, "route": f.route, "confidence": round(f.confidence, 2),
            "owner": owner(d.code), "deadline": _deadline(windows, case, item, waiting), "waiting": waiting,
            "deadline_info": for_item(windows, case.payer, case.service_date, item.last),
            "payer_due": payer_due if waiting else None, "package": package, "in_followup": in_followup,
            "ready_reason_en": f.note, "ready_reason_ar": f.note_ar,
            "work_kind": "correction" if f.action == ACTION_CORRECT else "reply" if c["bucket"] == READY else c["bucket"],
            "request": request.as_dict() if request is not None else None,
            "on_file": [{"doc_ref": doc.doc_ref, "doc_type": doc.doc_type, "title": doc.title} for doc in on_file],
            "resolution": resolution, "queue": queue_of(d.code, c["bucket"], f.action, f.tasks),
            "candidate": next(({**e.data, "decided_on": e.data["decided_on"], "valid_until": e.data["valid_until"]}
                               for e in f.evidence if f.corrections.get("confirm_pa") and e.kind == "approval"), None),
            "small": d.at_stake < small_sar, "partly_paid": bool(case.paid_items), "department": case.department,
            "encounter_type": case.encounter_type,
            "state": (states or {}).get((case.claim_ref, item.seq)),
            # the treating doctor (staff, not the patient) and the latest question to them (C9, C41)
            "doctor": case.identifiers.get("doctor"), "query": (queries or {}).get((case.claim_ref, item.seq)),
            **_pharmacy(item, d.code, list(case.diagnoses)),
            **({"benefits": benefits.for_line(tables, case.payer, item.service_name)}
               if tables and d.code in benefits.LIMIT_CODES else {}),
        })
    glance = [{k: x.get(k) for k in ("item_seq", "service_name", "bucket", "in_followup", "state", "queue")} for x in out]
    claim_stake = round(sum(x["at_stake"] for x in out), 2)
    for x in out:  # the claim's own totals, for the package of the whole claim
        x["claim_lines"], x["claim_at_stake"] = len(out), claim_stake
        x["claim_overview"] = glance
    return out


def _pharmacy(item: ItemView, code: str | None, diagnoses: list[str]) -> dict[str, Any]:
    """A medicine line's arithmetic and SFDA answer (C25): units a day from the sheet's days' supply, and for a
    "not approved by the Saudi FDA" denial what the SFDA source says (today: not checked, and the line says so)."""
    if router.service_kind(item) != router.MEDICATION:
        return {}
    out: dict[str, Any] = {}
    days = (item.details or {}).get("days_supply")
    with suppress(TypeError, ValueError):
        if (supply := pharmacy.supply(float(item.quantity or 0), float(days) if days else None)) is not None:
            out["supply"] = supply
    if code == "CV-4-10":
        answer = pharmacy.SFDA.check(item.sbs_code or item.service_code, item.service_name, diagnoses)
        out["sfda"] = {"status": answer.status, "en": answer.en, "ar": answer.ar}
    return out


def _cut_claims(db: Session, tenant: str, sites: frozenset[int] | None) -> list[str]:
    """The tenant's claims (or some branches') with an item whose latest decision cut it."""
    query = (select(Claim.claim_ref, ClaimDecision.item_seq, ClaimDecision.round, ClaimDecision.outcome)
             .join(Claim, Claim.id == ClaimDecision.claim_id).where(Claim.tenant_id == tenant))
    if sites is not None:
        query = query.where(branches.clause(Claim.site_id, sites))
    latest: dict[tuple[str, int], tuple[int, str]] = {}
    for ref, seq, round_, outcome in db.execute(query):
        if (ref, seq) not in latest or round_ > latest[(ref, seq)][0]:
            latest[(ref, seq)] = (round_, outcome)
    return sorted({ref for (ref, _seq), (_r, outcome) in latest.items() if outcome != "approved"})


def _packages(db: Session, tenant: str) -> dict[str, dict]:
    """The latest package of each claim (superseded drafts left out)."""
    out: dict[str, RecoveryPackage] = {}
    for p in db.scalars(select(RecoveryPackage).where(RecoveryPackage.tenant_id == tenant,
                                                      RecoveryPackage.status != "superseded")):
        if p.claim_ref not in out or (p.round, p.id) > (out[p.claim_ref].round, out[p.claim_ref].id):
            out[p.claim_ref] = p
    return {ref: {"id": p.id, "status": p.status, "round": p.round,
                  "sent_on": p.sent_on.isoformat() if p.sent_on else None,
                  "covered_items": sorted(sent_items(p.body))} for ref, p in out.items()}


def stored_resolutions(db: Session, tenant: str) -> dict[tuple[str, int], dict]:
    """The latest stage 2 outcome per denied item."""
    out: dict[tuple[str, int], dict] = {}
    for r in db.scalars(select(RecoveryResolution).where(RecoveryResolution.tenant_id == tenant)
                        .order_by(RecoveryResolution.id)):
        out[(r.claim_ref, r.item_seq)] = {**(r.body or {}), "id": r.id, "doc_ref": r.doc_ref,
                                          "created_at": r.created_at, "stored": True}
    return out


def paper_path(data_dir: str | Path, tenant: str, doc_ref: str) -> Path:
    """Where an uploaded paper's own file is kept (encrypted with RCM_DATA_KEY through rcm.batch.storage)."""
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", f"{tenant}/{doc_ref}")
    return Path(data_dir) / "papers" / f"{safe}.bin"


def doctor_queries(db: Session, tenant: str) -> dict[tuple[str, int], dict]:
    """The latest question to a treating doctor per line (C9): its status and times, never its content. Whether it
    expired or is overdue depends on the hour, so it is worked out when the line is shown (`rcm.recovery_agent.desk`)."""
    names = {c.id: c.name for c in db.scalars(select(Clinician).where(Clinician.tenant_id == tenant))}
    out: dict[tuple[str, int], dict] = {}
    for r in db.scalars(select(ClinicianLink).where(ClinicianLink.tenant_id == tenant).order_by(ClinicianLink.id)):
        out[(r.claim_ref, r.item_seq)] = {"id": r.id, "status": r.status, "created_at": r.created_at,
                                          "expires_at": r.expires_at, "answered_at": r.answered_at,
                                          "clinician": names.get(r.clinician_id) if r.clinician_id else None}
    return out


def line_states(db: Session, tenant: str) -> dict[tuple[str, int], dict]:
    """What people decided about lines outside a package (written off, sent to patient accounts)."""
    return {(r.claim_ref, r.item_seq): {"state": r.state, "by": r.created_by, "at": r.created_at, "reason": r.reason}
            for r in db.scalars(select(RecoveryLineState).where(RecoveryLineState.tenant_id == tenant))}


def recovery_settings(db: Session, tenant: str) -> dict[str, Any]:
    """The organization's recovery settings, defaults filled in: small lines, the output mode, four eyes."""
    row = db.get(Tenant, tenant)
    config = (row.config_json or {}) if row is not None else {}
    saved = config.get("recovery") or {}
    return {"small_sar": saved.get("small_sar", SMALL_SAR), "output": saved.get("output", "portal"),
            "four_eyes": bool(saved.get("four_eyes")), "attachment_mb": saved.get("attachment_mb", 5.0),
            "mn_floor": saved.get("mn_floor", 100.0),
            # the clinical reviewer (C38, C51): shadow until measured; supervised in a pilot shows its verdict as a trial
            "reviewer": saved.get("reviewer", "shadow") if saved.get("reviewer") in reviewer.MODES else "shadow",
            "pilot": config.get("pilot")}  # a validation month (C49): its payers, dates and baseline, set by Teriaq


def view_of(row: dict[str, Any]) -> str:
    """Where a line sits in its queue: done once decided; the close lines split into the write-off basket and patient
    accounts; the rest by bucket."""
    if row.get("state"):
        return "done"
    if row["bucket"] == CLOSE:
        return "patient" if row["pathway"] == PATIENT_COLLECTION else "writeoff"
    return row["bucket"]


def revision(db: Session, tenant: str) -> tuple:
    """What a triage depends on; when any of it changes, the triage is computed again."""
    parts: list = []
    for model in (Claim, ClaimDocument, RecoveryResolution, PriorAuthorization, Member, Contract, RecoveryLineState,
                  ApprovalLink, BenefitTable):
        parts += list(db.execute(select(func.count(model.id), func.max(model.id)).where(model.tenant_id == tenant)).one())
    parts += list(db.execute(select(func.count(ClaimDecision.id), func.max(ClaimDecision.id))
                             .join(Claim, Claim.id == ClaimDecision.claim_id).where(Claim.tenant_id == tenant)).one())
    for part in (ContractPrice, ContractClause):
        parts += list(db.execute(select(func.count(part.id), func.max(part.id))
                                 .join(Contract, Contract.id == part.contract_id).where(Contract.tenant_id == tenant)).one())
    parts += list(db.execute(select(func.count(PayerSetting.id), func.max(PayerSetting.updated_at))
                             .where(PayerSetting.tenant_id == tenant)).one())
    parts += list(db.execute(select(func.count(RecoveryPackage.id), func.max(RecoveryPackage.id),
                                    func.max(RecoveryPackage.reviewed_at), func.sum(RecoveryPackage.version))
                             .where(RecoveryPackage.tenant_id == tenant)).one())
    parts += list(db.execute(select(func.count(ClinicianLink.id), func.max(ClinicianLink.id),
                                    func.max(ClinicianLink.answered_at), func.max(ClinicianLink.decided_at),
                                    func.sum(ClinicianLink.attempts)).where(ClinicianLink.tenant_id == tenant)).one())
    return tuple(str(p) for p in parts)


def summarize(items: list[dict]) -> dict[str, Any]:
    """Lines, claims and money per bucket, per queue and view, the decided lines, and the closed lines by the team
    where they started."""
    queues = {q: {v: {"items": 0, "at_stake": 0.0, "expected": 0.0} for v in VIEWS} for q in QUEUES}
    for it in items:
        cell = queues[it["queue"]][view_of(it)]
        cell["items"] += 1
        cell["at_stake"] = round(cell["at_stake"] + it["at_stake"], 2)
        cell["expected"] = round(cell["expected"] + it.get("expected", 0.0), 2)
    decided = {s: {"items": 0, "at_stake": 0.0} for s in STATES}
    for it in items:
        if it.get("state"):
            d = decided[it["state"]["state"]]
            d["items"] += 1
            d["at_stake"] = round(d["at_stake"] + it["at_stake"], 2)
    buckets = {b: {"items": 0, "claims": 0, "at_stake": 0.0} for b in BUCKETS}
    claims: dict[str, set[str]] = {b: set() for b in BUCKETS}
    owners: dict[str, dict[str, float]] = {}
    for it in items:
        b = buckets[it["bucket"]]
        b["items"] += 1
        b["at_stake"] = round(b["at_stake"] + it["at_stake"], 2)
        claims[it["bucket"]].add(it["claim_ref"])
        if it["bucket"] == CLOSE:
            o = owners.setdefault(it["owner"], {"items": 0, "at_stake": 0.0})
            o["items"] += 1
            o["at_stake"] = round(o["at_stake"] + it["at_stake"], 2)
    for name, refs in claims.items():
        buckets[name]["claims"] = len(refs)
    return {"buckets": buckets, "items": len(items), "claims": len({i["claim_ref"] for i in items}),
            "at_stake": round(sum(i["at_stake"] for i in items), 2),
            "expected": round(sum(i.get("expected", 0.0) for i in items if not i.get("state")), 2),
            "queues": queues, "decided": decided,
            "close_owners": dict(sorted(owners.items(), key=lambda kv: -kv[1]["at_stake"]))}


def correction(case: CaseView, seq: int, number: str, title: str) -> dict[str, Any]:
    """What to do with an approval number the claim lacked: cancel (WI) and a new claim with it when nothing was paid;
    when the payer paid part of the claim, a re-adjudication Communication for the item instead (no cancel)."""
    if case.paid_items:
        return {"pa_ref": number, "cancel": False,
                "en": f"The approval notice ({title}) gives approval {number} for this service. Do not cancel claim "
                      f"{case.claim_ref}: the payer paid part of it. Send a re-adjudication Communication for item {seq} "
                      f"stating approval {number}, with the notice attached.",
                "ar": f"إشعار الموافقة ({router.iso(title)}) يذكر الموافقة {number} لهذه الخدمة. لا تُلغِ المطالبة "
                      f"{case.claim_ref}: دفعت شركة التأمين جزءًا منها. أرسل رسالة Communication لإعادة التقييم للبند {seq} "
                      f"تذكر الموافقة {number} مع إرفاق الإشعار."}
    return {"pa_ref": number, "cancel": True,
            "en": f"The approval notice ({title}) gives approval {number} for this service. Cancel claim {case.claim_ref} "
                  f"(reason: wrong information) and send it again with approval number {number}.",
            "ar": f"إشعار الموافقة ({router.iso(title)}) يذكر الموافقة {number} لهذه الخدمة. ألغِ المطالبة {case.claim_ref} "
                  f"(سبب الإلغاء: معلومة خاطئة) وأرسلها من جديد ومعها رقم الموافقة {router.iso(number)}."}


def _approval_number(found: list[sufficiency.Quote]) -> str | None:
    """The approval reference in the notice's own words (the sentence the gate quoted), if it has one."""
    quote = next((q for q in found if q.key == "approval_number"), None)
    if quote is None:
        return None
    after = re.split(r"(?i)pre-?auth\w*|authori[sz]ation|approval|موافقة", quote.text, maxsplit=1)[-1]
    m = REFERENCE.search(after.upper())
    return m.group(0) if m and m.group(0) in quote.text.upper() else None


def request_of(spec: dict[str, Any]) -> router.DocRequest:
    """The router's request back from a line's row (`DocRequest.as_dict`)."""
    return router.DocRequest(spec["doc_type"], spec["why_en"], spec["why_ar"], tuple(tuple(g) for g in spec["groups"]),
                             spec["named_by_payer"], tuple(spec["alternatives"]), tuple(spec.get("extras") or ()),
                             tuple((d["day"], d["date"]) for d in spec.get("days") or ()))


class TriageService:
    """The tenant's triage, computed once per change of its claims, answers, documents, packages or knowledge base."""

    def __init__(self, sessions: sessionmaker[Session], client: LlmClient | None = None,
                 data_dir: str | Path | None = None, reviewer_client: LlmClient | None = None,
                 secret: str = "") -> None:
        """`client` may help the paper reader (never in the API path); `reviewer_client` is the clinical reviewer's
        strong model, run in shadow after a paper is kept (`shadow_review`), None while the owner keeps it off."""
        self.sessions, self.client, self.reviewer_client = sessions, client, reviewer_client
        self.secret = secret  # the per-case date shift of the patient-data scrubber (rcm.recovery_agent.phi)
        self.data_dir = Path(data_dir if data_dir is not None else get_settings().data_dir)  # the papers' own files
        self._cache: OrderedDict[tuple, tuple[float, list[dict], float]] = OrderedDict()
        self._lock = Lock()

    def items(self, tenant: str, sites: frozenset[int] | None = None, *, refresh: bool = False) -> list[dict]:
        with self.sessions() as db:
            key = (tenant, tuple(sorted(sites)) if sites is not None else None, today(), revision(db, tenant))
            with self._lock:
                if not refresh and key in self._cache and time.monotonic() - self._cache[key][0] < self._cache[key][2]:
                    self._cache.move_to_end(key)
                    return deepcopy(self._cache[key][1])
            refs = _cut_claims(db, tenant, sites)
            resolutions = stored_resolutions(db, tenant)
            packages = _packages(db, tenant)
            states = line_states(db, tenant)
            queries = doctor_queries(db, tenant)
            small_sar = float(recovery_settings(db, tenant)["small_sar"])
            rates = outcomes.learned_rates(db, tenant)  # the organization's own answered appeals, once there are enough
            tables = benefits.tables(db, tenant)
        started = time.monotonic()
        windows = Toolbox(self.sessions, tenant).resubmission_windows()
        out: list[dict] = []
        for ref in refs:
            tools = Toolbox(self.sessions, tenant)
            out += triage_case(tools, tools.get_case(ref), windows, resolutions, packages.get(ref), states, small_sar,
                               queries, tables)
        priority.annotate(out, learned=lambda payer, code: rates.get((payer, code)))
        out = priority.order(out)
        keep = min(CACHE_TTL_MAX_SECONDS, max(CACHE_TTL_SECONDS, CACHE_TTL_FACTOR * (time.monotonic() - started)))
        with self._lock:
            self._cache[key] = (time.monotonic(), deepcopy(out), keep)
            while len(self._cache) > CACHE_SIZE:
                self._cache.popitem(last=False)
        return out

    def waiting(self, tenant: str, sites: frozenset[int] | None = None) -> list[bulk.Waiting]:
        """The lines that wait for a paper (the "one paper" bucket), with the claim's file number to match by (C10)."""
        rows = [r for r in self.items(tenant, sites) if r["bucket"] == DOCUMENT and r.get("request")
                and r["request"]["doc_type"] != "contract"]
        tools = Toolbox(self.sessions, tenant)
        mrns: dict[str, str | None] = {}
        for ref in {r["claim_ref"] for r in rows}:
            try:
                mrns[ref] = str(tools.get_case(ref).identifiers.get("mrn") or "") or None
            except LookupError:
                mrns[ref] = None
        return [bulk.Waiting(r["claim_ref"], r["item_seq"], r["request"]["doc_type"],
                             tuple(r["request"].get("alternatives") or ()), r["service_name"],
                             r["service_date"] if isinstance(r["service_date"], date)
                             else date.fromisoformat(str(r["service_date"])[:10]), mrns.get(r["claim_ref"]))
                for r in rows]

    def read_drop(self, tenant: str, sites: frozenset[int] | None, user: str,
                  files: list[tuple[str, bytes]]) -> dict[str, Any]:
        """A folder of papers (C10): each read, matched to the line that waits for it, and read for that line when the
        match is sure; the rest listed for a person. Raises bulk.BulkError over the drop's limits."""
        papers = bulk.unpack(files)
        lines = self.waiting(tenant, sites)
        results: list[dict[str, Any]] = []
        for name, content in papers:
            row: dict[str, Any] = {"file": name[:300], "status": bulk.UNREADABLE, "by": None, "candidates": [],
                                   "claim_ref": None, "item_seq": None, "sufficient": None, "scan": None}
            try:
                if not content:
                    raise extract.Unreadable("The file is larger than 15 MB.", "حجم الملف أكبر من 15 ميجابايت.")
                paper = extract.read(content, name)
            except extract.Unreadable as exc:
                results.append({**row, "message_en": str(exc), "message_ar": exc.ar})
                continue
            m = bulk.match(name, "\n".join(t for _r, t in paper.sections), lines)
            row.update(status=m.status, by=m.by, candidates=[c.brief() for c in m.candidates],
                       message_en=m.message_en, message_ar=m.message_ar, scan=paper.scan)
            if m.status == bulk.READ and m.line is not None:
                row.update(claim_ref=m.line.claim_ref, item_seq=m.line.item_seq, service_name=m.line.service_name)
                try:
                    reading = self.evaluate(tenant, m.line.claim_ref, m.line.item_seq, user, sections=paper.sections,
                                            title=name.rsplit("/", 1)[-1][:300], content_type=extract.content_type(name),
                                            original=content, source={"scan": paper.scan} if paper.scan else None)
                    row["sufficient"] = bool(reading.get("sufficient"))
                except (NoPaperNeeded, NotDenied):  # e.g. another paper of the same drop already answered it
                    row.update(status=bulk.NOT_NEEDED, message_en="This line no longer waits for a paper (another "
                               "paper already answered it).", message_ar="لم يعد هذا السطر ينتظر مستندًا (أجاب عنه "
                               "مستند آخر).")
            results.append(row)
        log.info("bulk drop read: %d papers", len(results))
        return {"results": results, "summary": bulk.summary(results)}

    def one(self, tenant: str, claim_ref: str, seq: int) -> tuple[Toolbox, CaseView, DeniedItem, dict]:
        tools = Toolbox(self.sessions, tenant)
        try:
            case = tools.get_case(claim_ref)
        except LookupError as exc:
            raise NotDenied(claim_ref) from exc
        denied = next((d for d in denied_items(case) if d.item.seq == seq), None)
        if denied is None:
            raise NotDenied(f"{claim_ref}/{seq}")
        with self.sessions() as db:
            resolutions = stored_resolutions(db, tenant)
            package = _packages(db, tenant).get(claim_ref)
            states = line_states(db, tenant)
            queries = doctor_queries(db, tenant)
            tables = benefits.tables(db, tenant)
        row = next(r for r in triage_case(tools, case, tools.resubmission_windows(), resolutions, package, states,
                                          queries=queries, tables=tables) if r["item_seq"] == seq)
        return tools, case, denied, row

    def evaluate(self, tenant: str, claim_ref: str, seq: int, user: str, *, sections: list[tuple[str, str]] | None = None,
                 title: str = "", content_type: str = "text/plain", doc_ref: str | None = None,
                 original: bytes | None = None, addendum: str | None = None,
                 source: dict[str, Any] | None = None) -> dict[str, Any]:
        """Stage 2 for one denied item: the paper uploaded for it (`sections`, `title`), or one already on file
        (`doc_ref`), read against what the router asked for. `original` is the uploaded file itself, kept (encrypted)
        for a real organization so the one PDF for the payer's portal can carry its pages. `addendum`: a treating
        doctor's late entry the claims physician took (C9), read with the line's paper on file and kept with it.

        A clinical line is also read against its criteria card by the clinical reviewer's rules (C33): the crosswalk
        is shown; an active (clinician-approved) card is the standard the paper must meet. Stay days cut (C27) are
        read day by day."""
        tools, case, denied, row = self.one(tenant, claim_ref, seq)
        spec = row["request"]
        if spec is None or spec["doc_type"] == "contract":
            raise NoPaperNeeded(f"{claim_ref}/{seq}")
        request = request_of(spec)
        on_file: DocView | None = None
        if doc_ref is not None:
            on_file = next((d for d in case.documents if d.doc_ref == doc_ref), None)
            if on_file is None:
                raise NotDenied(doc_ref)
            sections = [(s["ref"], s.get("text") or "") for s in on_file.sections]
            title = on_file.title
        if addendum is not None:  # the note on file (if any) with the doctor's late entry after it: one paper
            prior = (row.get("resolution") or {}).get("doc_ref")
            paper = next((d for d in case.documents if d.doc_ref == prior), None) if prior else None
            sections = [*((s["ref"], s.get("text") or "") for s in (paper.sections if paper else [])), ("addendum", addendum)]
            title = f"{paper.title} + addendum (late entry)" if paper else "Addendum (late entry)"
        with self.sessions() as db:
            synthetic = is_sandbox(db, tenant)
            settings = recovery_settings(db, tenant)
        item = denied.item
        others = tuple(i.service_name for i in case.items if i.seq != seq)
        facts = sufficiency.Item(case.claim_ref, item.seq, item.service_code, item.service_name, item.sbs_code,
                                 denied.code, denied.at_stake, case.service_date.isoformat(), case.payer,
                                 denied.info_request or denied.remark or "")
        day_rows: list[dict[str, Any]] | None = None
        if request.days:  # days of a stay cut: each denied day argued with a sentence of that day
            day_kind = request.groups[0][0] if request.groups else "acute_day"  # acute_day | icu_care (ICU days)
            day_rows = stay.assess(sections or [], [stay.Day(n, date.fromisoformat(d)) for n, d in request.days], day_kind)
            enough = bool(day_rows) and all(r["status"] == "met" for r in day_rows)
            assessment = sufficiency.Assessment(enough, [sufficiency.Quote(day_kind, r["quote"], r["section"])
                                                         for r in day_rows if r["quote"]], [] if enough else [day_kind])
        else:
            assessment = sufficiency.assess(request, sections or [], item.service_name, (item.service_code, item.sbs_code),
                                            None if synthetic else bind(self.client, tenant), others)
        quantity_check: dict[str, Any] | None = None
        if request.doc_type == "prescription" and router.service_kind(item) == router.MEDICATION:  # C25
            quantity_check = pharmacy.check(float(item.quantity or 0), sections or [])
            if quantity_check["status"] == pharmacy.MORE:  # the prescription covers less than was claimed
                assessment = sufficiency.Assessment(False, assessment.found,
                                                    list(dict.fromkeys([*assessment.missing, "quantity"])),
                                                    assessment.read_by)
            elif quantity_check["status"] == pharmacy.COVERED and not any(q.key == "quantity" for q in assessment.found):
                assessment.found.append(sufficiency.Quote("quantity", quantity_check["quote"], quantity_check["section"]))
        review: dict[str, Any] | None = None
        if (denied.code or "")[:2] in CLINICAL_FAMILIES and day_rows is None:
            with self.sessions() as db:
                choice = cards.choose(db, tenant, item.service_name, router.service_kind(item), case.payer, request)
            review = reviewer.review(choice, sections or [], item.service_name, (item.service_code, item.sbs_code), others,
                                     list(case.diagnoses), denied.at_stake, float(settings["mn_floor"]))
            review["mode"] = settings["reviewer"]
            if choice.status == "active":  # a clinician-approved card is the standard the paper is read against (C31)
                met = [f for f in review["findings"] if f["status"] == reviewer.MET and f["type"] in router.CRITERIA]
                assessment = sufficiency.Assessment(
                    review["verdict"] == reviewer.APPEAL_READY,
                    [sufficiency.Quote(f["type"], f["quote"], f["section"]) for f in met],
                    [f["type"] for f in reviewer.missing(choice, review["findings"])], assessment.read_by)
        body: dict[str, Any] = {
            "claim_ref": claim_ref, "item_seq": seq, "doc_type": request.doc_type, "title": title,
            "sufficient": assessment.sufficient, "read_by": assessment.read_by,
            "found": [q.as_dict() for q in assessment.found],
            "missing": [{"key": k, "en": router.CRITERIA[k].en, "ar": router.CRITERIA[k].ar} for k in assessment.missing],
            "justification": None, "cdi_query": None, "communication": None, "communication_notes": [],
            "correction": None, "unsupported": [], "days": day_rows, "review": review,
            "quantity_check": quantity_check, **(source or {})}
        kind = on_file.doc_type if on_file is not None else request.doc_type
        if not assessment.sufficient:
            body["cdi_query"] = (stay.cdi_query(facts, day_rows, title) if day_rows is not None
                                 else sufficiency.cdi_query(facts, request, assessment, title, kind))
        elif request.doc_type == "prior_auth_response" and (number := _approval_number(assessment.found)):
            body["correction"] = correction(case, seq, number, title)
        else:
            regulation = {"ref": "90-13"} if tools.regulation(SOURCE_EXEC, "90-13") is not None else None
            if day_rows is not None:
                note = stay.justification(facts, day_rows, item.unit_price, title, regulation)
                said = " ".join([*(f"{r['day']} {r['date']}" for r in day_rows), f"{item.unit_price:.2f}",
                                 f"{item.unit_price * len(day_rows):.2f}", str(len(day_rows))])
                body["unsupported"] = [t for t in sufficiency.unsupported(note["en"], facts, assessment, regulation, title)
                                       if t not in said]
            else:
                note = sufficiency.justification(facts, request, assessment, title, regulation, kind)
                body["unsupported"] = sufficiency.unsupported(note["en"], facts, assessment, regulation, title)
            body["justification"] = note
            body["communication"] = sufficiency.communication(facts, note["en"], title, content_type)
            body["communication_notes"] = sufficiency.communication_notes(facts, solicited=bool(denied.info_request))
        paper_text = [{"ref": ref, "text": text} for ref, text in sections or []]  # for the split screen (C34)
        if synthetic:
            return {**body, "stored": False, "paper": paper_text}
        with self.sessions() as db:
            from rcm.claims.ingest import _guard  # real clinical text is kept only encrypted in prod

            _guard(db, tenant)
            claim = db.scalar(select(Claim).where(Claim.tenant_id == tenant, Claim.claim_ref == claim_ref))
            if claim is None:  # deleted while the paper was read
                raise NotDenied(claim_ref)
            if on_file is None:
                doc_ref = self._new_ref(db, tenant, claim_ref)
                db.add(ClaimDocument(tenant_id=tenant, claim_id=claim.id, doc_ref=doc_ref, doc_type=request.doc_type,
                                     title=title[:300] or request.doc_type, origin=ORIGIN_UPLOADED,
                                     sections=[{"ref": ref, "heading": ref, "text": text} for ref, text in sections or []]))
            if original is not None and on_file is None and doc_ref is not None:
                target = paper_path(self.data_dir, tenant, doc_ref)
                target.parent.mkdir(parents=True, exist_ok=True)
                storage.write_file(target, original)
            row_ = RecoveryResolution(tenant_id=tenant, claim_ref=claim_ref, item_seq=seq, doc_type=request.doc_type,
                                      doc_ref=doc_ref, sufficient=assessment.sufficient, body=body, created_by=user)
            db.add(row_)
            db.add(AuditLog(tenant_id=tenant, user_id=user, action="recovery_paper_read", object_type="claim",
                            object_id=claim_ref, detail={"item": seq, "doc_type": request.doc_type,
                                                         "sufficient": assessment.sufficient}))
            db.commit()
            return {**body, "id": row_.id, "doc_ref": doc_ref, "stored": True, "paper": paper_text}

    def paper(self, tenant: str, claim_ref: str, seq: int) -> dict[str, Any] | None:
        """The text of the paper the line's kept reading came from (the split screen, C34), with that reading's
        quotes; None when nothing was kept."""
        _tools, case, _denied, row = self.one(tenant, claim_ref, seq)
        reading = row.get("resolution") or {}
        doc = next((d for d in case.documents if d.doc_ref == reading.get("doc_ref")), None)
        if doc is None:
            return None
        return {"doc_ref": doc.doc_ref, "title": doc.title,
                "sections": [{"ref": s.get("ref"), "text": s.get("text") or ""} for s in doc.sections],
                "quotes": [q.get("quote") for q in reading.get("found") or [] if q.get("quote")]}

    def shadow_review(self, tenant: str, resolution_id: int) -> bool:
        """The clinical reviewer's model run on a kept reading, in the background (C33, C38): the patient taken out of
        the record first (rcm.recovery_agent.phi), its crosswalk and verdict stored beside the rules', never shown as
        its own before the release gate. Nothing runs for a synthetic organization or without the model."""
        if self.reviewer_client is None:
            return False
        with self.sessions() as db:
            if is_sandbox(db, tenant):
                return False
            res = db.get(RecoveryResolution, resolution_id)
            if res is None or res.tenant_id != tenant or not (res.body or {}).get("review"):
                return False
            claim_ref, seq, doc_ref = res.claim_ref, res.item_seq, res.doc_ref
            settings = recovery_settings(db, tenant)
        _tools, case, denied, row = self.one(tenant, claim_ref, seq)
        doc = next((d for d in case.documents if d.doc_ref == doc_ref), None)
        if doc is None or row["request"] is None:
            return False
        item = denied.item
        with self.sessions() as db:
            choice = cards.choose(db, tenant, item.service_name, router.service_kind(item), case.payer,
                                  request_of(row["request"]), active_only=False)
        known = {k: str(v) for k, v in case.identifiers.items() if k in ("mrn", "visit", "doctor") and v}
        scrubber = phi.Scrubber(phi.case_shift(claim_ref, self.secret), known)
        result = reviewer.review(choice, [(s["ref"], s.get("text") or "") for s in doc.sections], item.service_name,
                                 (item.service_code, item.sbs_code), tuple(i.service_name for i in case.items if i.seq != seq),
                                 list(case.diagnoses), denied.at_stake, float(settings["mn_floor"]),
                                 client=bind(self.reviewer_client, tenant), scrubber=scrubber)
        if result.get("model") is None:
            return False
        with self.sessions() as db:
            res = db.get(RecoveryResolution, resolution_id)
            if res is None:
                return False
            body = dict(res.body or {})
            body["review"] = {**(body.get("review") or {}), "model": {**result["model"], "card": result["card"]}}
            res.body = body
            db.commit()
        log.info("clinical review in shadow stored for resolution %s", resolution_id)
        return True

    @staticmethod
    def _new_ref(db: Session, tenant: str, claim_ref: str) -> str:
        n = 1
        while db.scalar(select(ClaimDocument.id).where(ClaimDocument.tenant_id == tenant,
                                                       ClaimDocument.doc_ref == f"DOC-{claim_ref}-U{n}")):
            n += 1
        return f"DOC-{claim_ref}-U{n}"


def export(items: list[dict], lang: str = "en") -> bytes:
    """The triage as a workbook: one row per denied line, then the justifications and the doctors' queries."""
    ar = lang == "ar"
    w, head = WORDS["ar" if ar else "en"], HEADERS["ar" if ar else "en"]
    rows, notes, queries = [], [], []
    for it in items:
        req = it.get("request") or {}
        res = it.get("resolution") or {}
        rows.append({
            "claim": it["claim_ref"], "item": it["item_seq"], "payer": (it.get("payer_ar") if ar else None) or it["payer"],
            "service": f"{it['service_code']} {it['service_name']}".strip(), "code": it["code"] or "",
            "meaning": (it["meaning_ar"] if ar else it["meaning_en"]) or "", "amount": it["at_stake"],
            "expected": it.get("expected", ""), "queue": w["queue"].get(it.get("queue", ""), ""),
            "deadline": it["deadline"].isoformat() if it.get("deadline") else "",
            "bucket": w["bucket"][it["bucket"]], "pathway": w["pathway"][it["pathway"]],
            "action": ((it.get("fix_ar") or it.get("summary_ar")) if ar else (it.get("fix_en") or it.get("summary_en"))) or "",
            "paper": req.get("label_ar" if ar else "label_en", ""), "why": req.get("why_ar" if ar else "why_en", ""),
            "look_for": ("، " if ar else "; ").join(x["ar" if ar else "en"] for x in req.get("look_for", [])),
            "owner": w["owner"][it["owner"]],
            "status": w["status"]["ready" if res.get("sufficient") else "cdi"] if res else ""})
        text = res.get("correction") or res.get("justification")
        if text:
            notes.append({"claim": it["claim_ref"], "item": it["item_seq"], "text_en": text["en"], "text_ar": text["ar"]})
        if res.get("cdi_query"):
            queries.append({"claim": it["claim_ref"], "item": it["item_seq"], "text_en": res["cdi_query"]["en"],
                            "text_ar": res["cdi_query"]["ar"]})
    frames = (pd.DataFrame(rows, columns=list(SHEET_COLUMNS)),
              pd.DataFrame(notes, columns=["claim", "item", "text_en", "text_ar"]),
              pd.DataFrame(queries, columns=["claim", "item", "text_en", "text_ar"]))
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for name, frame in zip(w["sheets"], frames, strict=True):
            frame.map(sanitize_cell).rename(columns=head).to_excel(writer, index=False, sheet_name=name)
            if ar:
                writer.sheets[name].sheet_view.rightToLeft = True
    return buffer.getvalue()
