"""The criteria cards (docs/recovery_change_plan.md C31, C32, C36): for a service family, what shows a service of it was
needed, criterion by criterion, so a denied line's paper is read against the family's own standard instead of only the
generic triangle (the complaint, the examination, the reason).

A card has typed criteria, each of a kind the reader already finds in a paper (rcm.recovery_agent.sufficiency: a red
flag, an abnormal result, a treatment that failed, the statement of need ...) or a diagnosis on the claim
(`diagnosis_codes`), grouped: a paper answers the payer when every group has one criterion met. Each card says what
counts as evidence and its source.

**Who writes them.** Cards are written by a clinician in our own words, with citations; no licensed criteria (MCG,
InterQual) are copied, and each source's terms are checked before release (C31, round 4). The ten cards seeded here are
**drafts** from general practice, with no sources yet: a draft is never used for what the hospital sees. A version is
used only once a named clinician approved it and it was activated; until then the shown reading is the generic triangle
(the router's request) and a draft may only feed the reviewer's shadow run (C38).

**Choosing the card** (C32): the organization's own card first, then the shared library's, then the generic triangle;
the card used is stored with the reading. A payer's own condition (C36), added by the organization's claims physician
from what the payer wrote, is shown on the card and, when it is a diagnosis condition, checked against the claim.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, sessionmaker

from rcm.db.world_models import CriteriaCard, CriteriaCardVersion, PayerCriterion
from rcm.recovery_agent.router import CRITERIA, DocRequest

LIBRARY = "teriaq-draft"  # who wrote the seeded drafts (a clinician reviews them before any is approved)
DIAGNOSIS = "diagnosis_codes"  # a criterion met by a diagnosis on the claim (ICD-10-AM prefixes)
TYPES = (*CRITERIA, DIAGNOSIS)
STATUSES = ("draft", "approved", "active", "retired")
DRAFT_NOTE = ("A draft written by Teriaq's team from general clinical practice, in our own words. A clinician reviews it, "
              "cites its sources (title, edition, section, date read) and approves it before it is used.")
DRAFT_NOTE_AR = ("مسودة كتبها فريق ترياق من الممارسة السريرية العامة وبصياغتنا. يراجعها طبيب ويوثّق مصادرها (العنوان والإصدار "
                 "والقسم وتاريخ القراءة) ويعتمدها قبل استخدامها.")


def _c(key: str, kind: str, en: str, ar: str, evidence_en: str, evidence_ar: str, document: str = "opd_note",
       codes: tuple[str, ...] = ()) -> dict[str, Any]:
    out: dict[str, Any] = {"key": key, "type": kind, "en": en, "ar": ar, "evidence_en": evidence_en,
                           "evidence_ar": evidence_ar, "document": document}
    if codes:
        out["codes"] = list(codes)
    return out


_NEED = _c("indication", "indication", "Why this service was needed, in the ordering doctor's words",
           "سبب الحاجة إلى هذه الخدمة بكلمات الطبيب الطالب",
           "A sentence that names the service and gives the finding, result or failed treatment that called for it",
           "جملة تذكر الخدمة ومعها العرض أو النتيجة أو العلاج غير المجدي الذي استدعاها")
_EXAM = _c("exam", "exam", "The examination at the visit", "الفحص السريري في الزيارة",
           "The findings of the examination (tenderness, range of movement, power, reflexes ...)",
           "نتائج الفحص (الألم عند الضغط، مدى الحركة، القوة، المنعكسات ...)")
_FLAGS = _c("red_flags", "red_flags", "A warning sign (red flag)", "علامة خطورة",
            "New weakness or numbness, a change in bladder or bowel control, fever, unexplained weight loss, a history "
            "of cancer, significant trauma, or another sign a clinician names", "ضعف أو تنميل جديد، تغير في التحكم بالمثانة أو "
            "الأمعاء، حمى، فقدان وزن غير مبرر، تاريخ سرطان، إصابة شديدة، أو علامة أخرى يحددها الطبيب")
_FAILED = _c("failed_treatment", "failed_treatment", "A first treatment that did not work", "علاج أول لم ينجح",
             "What was tried (medicines, physiotherapy, rest), for how long, and that it did not help (the usual "
             "length is for the reviewing clinician to set)", "ما جُرِّب (أدوية، علاج طبيعي، راحة) ومدته وأنه لم يُجدِ "
             "(المدة المعتادة يحددها الطبيب المراجع)")
_RESULT = _c("results", "results", "An abnormal result that calls for it", "نتيجة غير طبيعية تستدعيها",
             "A result named as abnormal, raised or low, with its value when there is one",
             "نتيجة موصوفة بأنها غير طبيعية أو مرتفعة أو منخفضة، مع قيمتها إن وجدت", "lab_result")
_VITALS = _c("vitals", "vitals", "The vital signs at the visit", "العلامات الحيوية في الزيارة",
             "Blood pressure, pulse, temperature, oxygen saturation", "ضغط الدم والنبض والحرارة وتشبع الأكسجين")
_HISTORY = _c("history", "history", "A known condition that calls for it", "مرض معروف يستدعيها",
              "The relevant past history (a chronic condition being monitored)", "التاريخ المرضي ذو الصلة (مرض مزمن يُتابَع)")
_PLAN = _c("plan", "plan", "The treatment plan and its goals", "الخطة العلاجية وأهدافها",
           "What is planned, how many sessions, and what it should achieve", "ما هو مخطط، وعدد الجلسات، وما يُراد تحقيقه",
           "treatment_plan")

DRAFTS: tuple[dict[str, Any], ...] = (
    {"key": "mri-lumbar", "title_en": "MRI of the lumbar spine", "title_ar": "رنين مغناطيسي للفقرات القطنية",
     "match": {"kinds": ["imaging"], "all": [["MRI", "MAGNETIC"], ["LUMBAR", "LUMBOSACRAL", "L-SPINE", "L SPINE", "LS SPINE"]]},
     "criteria": [_NEED, _FLAGS, _FAILED, _EXAM], "groups": [["indication"], ["red_flags", "failed_treatment"], ["exam"]]},
    {"key": "mri-cervical", "title_en": "MRI of the cervical spine", "title_ar": "رنين مغناطيسي للفقرات العنقية",
     "match": {"kinds": ["imaging"], "all": [["MRI", "MAGNETIC"], ["CERVICAL", "C-SPINE", "C SPINE", "NECK"]]},
     "criteria": [_NEED, _FLAGS, _FAILED, _EXAM], "groups": [["indication"], ["red_flags", "failed_treatment"], ["exam"]]},
    {"key": "mri-knee", "title_en": "MRI of the knee", "title_ar": "رنين مغناطيسي للركبة",
     "match": {"kinds": ["imaging"], "all": [["MRI", "MAGNETIC"], ["KNEE"]]},
     "criteria": [_NEED, _EXAM, _FAILED, _FLAGS], "groups": [["indication"], ["exam"], ["failed_treatment", "red_flags"]]},
    {"key": "ct-head", "title_en": "CT of the head", "title_ar": "أشعة مقطعية للرأس",
     "match": {"kinds": ["imaging"], "all": [["CT", "COMPUTED"], ["HEAD", "BRAIN", "SKULL"]]},
     "criteria": [_NEED, _FLAGS, _EXAM, _VITALS], "groups": [["indication"], ["red_flags"], ["exam", "vitals"]]},
    {"key": "ct-abdomen", "title_en": "CT of the abdomen and pelvis", "title_ar": "أشعة مقطعية للبطن والحوض",
     "match": {"kinds": ["imaging"], "all": [["CT", "COMPUTED"], ["ABDOMEN", "ABDOMINAL", "PELVIS", "KUB"]]},
     "criteria": [_NEED, _FLAGS, _RESULT, _EXAM, _VITALS],
     "groups": [["indication"], ["red_flags", "results"], ["exam", "vitals"]]},
    {"key": "vitamin-d", "title_en": "Vitamin D level", "title_ar": "مستوى فيتامين د",
     "match": {"kinds": ["lab"], "all": [["VITAMIN D", "25-OH", "25 OH", "25-HYDROXY", "CALCIFEROL"]]},
     "criteria": [_NEED, _c("diagnosis", DIAGNOSIS, "A diagnosis that calls for the test", "تشخيص يستدعي التحليل",
                            "Osteoporosis or osteomalacia, chronic kidney disease, malabsorption, a calcium or parathyroid "
                            "disorder, a known deficiency being treated", "هشاشة أو لين العظام، مرض الكلى المزمن، سوء "
                            "الامتصاص، اضطراب الكالسيوم أو الغدة الجار درقية، نقص معروف يُعالج", "claim",
                            ("M80", "M81", "M83", "N18", "K90", "E83.5", "E55", "E21")), _RESULT, _HISTORY],
     "groups": [["indication", "diagnosis", "results", "history"]]},
    {"key": "hba1c", "title_en": "HbA1c", "title_ar": "السكر التراكمي",
     "match": {"kinds": ["lab"], "all": [["HBA1C", "A1C", "GLYCATED", "GLYCOSYLATED"]]},
     "criteria": [_NEED, _c("diagnosis", DIAGNOSIS, "Diabetes or raised blood sugar on the claim", "سكري أو ارتفاع السكر في المطالبة",
                            "A diabetes diagnosis being monitored, or raised blood sugar being checked", "تشخيص سكري يُتابَع أو "
                            "ارتفاع سكر يُفحص", "claim", ("E10", "E11", "E13", "E14", "O24", "R73")), _RESULT, _HISTORY],
     "groups": [["indication", "diagnosis", "results", "history"]]},
    {"key": "lipid-profile", "title_en": "Lipid profile", "title_ar": "تحليل الدهون",
     "match": {"kinds": ["lab"], "all": [["LIPID", "CHOLESTEROL", "TRIGLYCERIDE", "LDL", "HDL"]]},
     "criteria": [_NEED, _c("diagnosis", DIAGNOSIS, "A condition that calls for it", "مرض يستدعيه",
                            "Dyslipidaemia being treated, heart or vessel disease, diabetes, chronic kidney disease",
                            "اضطراب الدهون المعالَج، أمراض القلب أو الأوعية، السكري، مرض الكلى المزمن", "claim",
                            ("E78", "I20", "I21", "I25", "I63", "E10", "E11", "N18")), _RESULT, _HISTORY],
     "groups": [["indication", "diagnosis", "results", "history"]]},
    {"key": "thyroid", "title_en": "Thyroid function tests", "title_ar": "وظائف الغدة الدرقية",
     "match": {"kinds": ["lab"], "all": [["TSH", "THYROID", "FT4", "FREE T4", "T3", "T4"]]},
     "criteria": [_NEED, _c("diagnosis", DIAGNOSIS, "A thyroid condition on the claim", "مرض غدة درقية في المطالبة",
                            "A thyroid disorder being treated or followed", "اضطراب في الغدة الدرقية يُعالج أو يُتابَع",
                            "claim", ("E00", "E01", "E02", "E03", "E04", "E05", "E06", "E07")), _RESULT, _HISTORY],
     "groups": [["indication", "diagnosis", "results", "history"]]},
    {"key": "physiotherapy", "title_en": "Physiotherapy sessions", "title_ar": "جلسات العلاج الطبيعي",
     "match": {"all": [["PHYSIO", "PHYSICAL THERAPY", "REHAB", "PHYSICAL THERAP"]]},
     "criteria": [_NEED, _EXAM, _PLAN, _FAILED], "groups": [["indication"], ["exam"], ["plan"]]},
)


@dataclass
class Choice:
    """The card a line is read against: a library or organization card version, or the generic triangle."""

    key: str
    version: int | None
    status: str  # active | draft | approved | generic
    title_en: str
    title_ar: str
    criteria: list[dict[str, Any]]
    groups: list[list[str]]
    sources: list[dict[str, Any]] = field(default_factory=list)
    note_en: str = ""
    note_ar: str = ""
    payer: list[dict[str, Any]] = field(default_factory=list)  # the payer's own conditions (C36)

    @property
    def ref(self) -> str:
        return f"{self.key}@{self.version}" if self.version else self.key

    def as_dict(self) -> dict[str, Any]:
        return {"key": self.key, "version": self.version, "status": self.status, "title_en": self.title_en,
                "title_ar": self.title_ar, "sources": self.sources, "note_en": self.note_en, "note_ar": self.note_ar,
                "payer": self.payer}


def generic(request: DocRequest) -> Choice:
    """The generic triangle: what the router asked the paper for (today's standard when a family has no card)."""
    criteria = [{"key": k, "type": k, "en": CRITERIA[k].en, "ar": CRITERIA[k].ar, "evidence_en": "", "evidence_ar": "",
                 "document": request.doc_type} for k in request.look_for if k in CRITERIA]
    return Choice("generic", None, "generic", "The clinical triangle", "المثلث السريري", criteria,
                  [list(g) for g in request.groups])


def _matches(match: dict[str, Any], service_name: str, kind: str) -> bool:
    name = f" {(service_name or '').upper()} "
    if match.get("kinds") and kind not in match["kinds"]:
        return False
    groups = match.get("all") or []
    return bool(groups) and all(any(w in name for w in words) for words in groups)


def seed_library(sessions: sessionmaker[Session]) -> int:
    """The shared drafts, once (idempotent): a card already in the library is never touched."""
    made = 0
    with sessions() as db:
        have = set(db.scalars(select(CriteriaCard.key).where(CriteriaCard.tenant_id.is_(None))))
        for d in DRAFTS:
            if d["key"] in have:
                continue
            card = CriteriaCard(tenant_id=None, key=d["key"], title_en=d["title_en"], title_ar=d["title_ar"],
                                match=d["match"], created_by=LIBRARY)
            db.add(card)
            db.flush()
            db.add(CriteriaCardVersion(card_id=card.id, number=1, status="draft", author=LIBRARY, body={
                "criteria": d["criteria"], "groups": d["groups"], "sources": [], "note_en": DRAFT_NOTE,
                "note_ar": DRAFT_NOTE_AR}))
            made += 1
        db.commit()
    return made


def _version(db: Session, card: CriteriaCard, active_only: bool) -> CriteriaCardVersion | None:
    rows = db.scalars(select(CriteriaCardVersion).where(CriteriaCardVersion.card_id == card.id)
                      .order_by(CriteriaCardVersion.number.desc())).all()
    active = next((v for v in rows if v.status == "active"), None)
    if active is not None or active_only:
        return active
    return next((v for v in rows if v.status != "retired"), None)


def payer_conditions(db: Session, tenant: str, key: str, payer: str) -> list[dict[str, Any]]:
    return [{"id": p.id, "kind": p.kind, "text": p.text, "codes": list(p.codes or []), "source": p.source,
             "created_by": p.created_by}
            for p in db.scalars(select(PayerCriterion).where(
                PayerCriterion.tenant_id == tenant, PayerCriterion.card_key == key, PayerCriterion.payer == payer,
                PayerCriterion.active.is_(True)).order_by(PayerCriterion.id))]


def choose(db: Session, tenant: str, service_name: str, kind: str, payer: str, request: DocRequest,
           active_only: bool = True) -> Choice:
    """The card a denied line is read against (C32): the organization's own, then the library's, then the generic
    triangle. `active_only` False also takes a card's newest draft (the reviewer's shadow run only)."""
    cards = db.scalars(select(CriteriaCard).where(or_(CriteriaCard.tenant_id == tenant, CriteriaCard.tenant_id.is_(None)))
                       .order_by(CriteriaCard.tenant_id.is_(None), CriteriaCard.id)).all()
    for card in cards:  # the organization's cards sort first
        if not _matches(card.match or {}, service_name, kind):
            continue
        version = _version(db, card, active_only)
        if version is None:
            continue
        body = version.body or {}
        return Choice(card.key, version.number, version.status, card.title_en, card.title_ar,
                      list(body.get("criteria") or []), [list(g) for g in body.get("groups") or []],
                      list(body.get("sources") or []), body.get("note_en", ""), body.get("note_ar", ""),
                      payer_conditions(db, tenant, card.key, payer))
    choice = generic(request)
    choice.payer = payer_conditions(db, tenant, "generic", payer)
    return choice


# ---- the library's lifecycle (C31): draft -> approved (a named clinician) -> active ----------------------------------
class CardError(ValueError):
    """A change the card's lifecycle does not allow (the message says why)."""


def listing(db: Session, tenant: str) -> list[dict[str, Any]]:
    """The cards this organization sees: the shared library and its own, each with its versions' statuses."""
    out = []
    for card in db.scalars(select(CriteriaCard).where(or_(CriteriaCard.tenant_id == tenant, CriteriaCard.tenant_id.is_(None)))
                           .order_by(CriteriaCard.tenant_id.is_(None), CriteriaCard.key)):
        versions = db.scalars(select(CriteriaCardVersion).where(CriteriaCardVersion.card_id == card.id)
                              .order_by(CriteriaCardVersion.number)).all()
        out.append({"key": card.key, "shared": card.tenant_id is None, "title_en": card.title_en,
                    "title_ar": card.title_ar, "match": card.match,
                    "versions": [_version_dict(v) for v in versions]})
    return out


def _version_dict(v: CriteriaCardVersion) -> dict[str, Any]:
    return {"number": v.number, "status": v.status, "body": v.body, "author": v.author,
            "clinical_reviewer": v.clinical_reviewer, "approved_by": v.approved_by, "approved_at": v.approved_at,
            "activated_at": v.activated_at, "created_at": v.created_at}


def card_row(db: Session, tenant: str, key: str) -> CriteriaCard:
    card = db.scalar(select(CriteriaCard).where(CriteriaCard.key == key, CriteriaCard.tenant_id == tenant))
    card = card or db.scalar(select(CriteriaCard).where(CriteriaCard.key == key, CriteriaCard.tenant_id.is_(None)))
    if card is None:
        raise LookupError(key)
    return card


def approve(db: Session, card: CriteriaCard, number: int, user: str, reviewer: str) -> CriteriaCardVersion:
    """A clinician approves a draft: their name is recorded, and the draft must cite its sources."""
    v = db.scalar(select(CriteriaCardVersion).where(CriteriaCardVersion.card_id == card.id,
                                                    CriteriaCardVersion.number == number))
    if v is None:
        raise LookupError(f"{card.key}@{number}")
    if v.status != "draft":
        raise CardError(f"only a draft can be approved (this version is {v.status})")
    if not (reviewer or "").strip():
        raise CardError("the reviewing clinician's name is required")
    if not (v.body or {}).get("sources"):
        raise CardError("a card is approved only with its sources (title, edition, section, date read)")
    v.status, v.clinical_reviewer, v.approved_by, v.approved_at = "approved", reviewer.strip()[:200], user, datetime.now(UTC)
    return v


def activate(db: Session, card: CriteriaCard, number: int) -> CriteriaCardVersion:
    v = db.scalar(select(CriteriaCardVersion).where(CriteriaCardVersion.card_id == card.id,
                                                    CriteriaCardVersion.number == number))
    if v is None:
        raise LookupError(f"{card.key}@{number}")
    if v.status != "approved":
        raise CardError(f"only an approved version can be activated (this version is {v.status})")
    for other in db.scalars(select(CriteriaCardVersion).where(CriteriaCardVersion.card_id == card.id,
                                                              CriteriaCardVersion.status == "active")):
        other.status = "retired"
    v.status, v.activated_at = "active", datetime.now(UTC)
    return v


def new_version(db: Session, card: CriteriaCard, body: dict[str, Any], user: str) -> CriteriaCardVersion:
    """A new draft of a card (its criteria, groups and sources), checked for shape."""
    criteria = body.get("criteria") or []
    keys = [c.get("key") for c in criteria]
    if not criteria or len(set(keys)) != len(keys):
        raise CardError("a card needs criteria with distinct keys")
    for c in criteria:
        if c.get("type") not in TYPES:
            raise CardError(f"{c.get('key')}: unknown criterion type {c.get('type')!r}")
    for g in body.get("groups") or []:
        if not g or any(k not in keys for k in g):
            raise CardError("every group lists criteria of the card")
    last = db.scalar(select(CriteriaCardVersion.number).where(CriteriaCardVersion.card_id == card.id)
                     .order_by(CriteriaCardVersion.number.desc()).limit(1)) or 0
    v = CriteriaCardVersion(card_id=card.id, number=last + 1, status="draft", author=user, body={
        "criteria": criteria, "groups": body.get("groups") or [[k] for k in keys],
        "sources": body.get("sources") or [], "note_en": body.get("note_en", ""), "note_ar": body.get("note_ar", "")})
    db.add(v)
    return v
