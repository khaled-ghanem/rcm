"""A doctor's approved dictation joins the patient's claim (docs/services/documentation.md, "Flow").

The verified form becomes a `clinical_note` document of the claim, one section per part of the form (only what the
doctor said: "Not documented" parts are left out) and a last section with the diagnoses the doctor approved. From then
on the claim check counts it among the claim's documents and the recovery agent can cite its sections as evidence
(`Toolbox` reads `claim_documents`). A claim that has no answer yet gets it as an attachment (it goes with the claim);
an answered claim keeps it on file (the agent may send it with an appeal). The claim itself is never changed: what was
submitted stays as submitted.

`claims_for` proposes the patient's claims (the same keyed patient hash on both sides), the nearest service date first.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from rcm.db.dictation_models import APPROVED, CHECKED, ClinicalDictationEncounter
from rcm.db.models import AuditLog
from rcm.db.world_models import ORIGIN_UPLOADED, Claim, ClaimDecision, ClaimDocument
from rcm.dictation.form import NOT_DOCUMENTED, SECTION_LABELS, SECTIONS
from rcm.platform.sandbox import is_sandbox
from rcm.world.kb import SandboxConflict

DOC_TYPE = "clinical_note"
MAX_SUGGESTIONS = 10


class NotApproved(ValueError):
    """Only a form the doctor approved may join a claim."""


class ClaimNotFound(LookupError):
    pass


def note_sections(form: dict, diagnoses: list[dict], doc_ref: str) -> list[dict]:
    """The form as citable sections (S1, S2, ...): what was said, then the approved diagnoses."""
    sections: list[dict] = []
    for key in SECTIONS:
        text = str((form or {}).get(key) or "").strip()
        if text and text != NOT_DOCUMENTED:
            sections.append({"ref": f"S{len(sections) + 1}", "heading": SECTION_LABELS[key][0], "text": text})
    if diagnoses:
        listed = "; ".join(f"{d['code']} {d.get('official_english_description', '')}".strip() for d in diagnoses)
        sections.append({"ref": f"S{len(sections) + 1}", "heading": "Diagnoses approved by the doctor", "text": listed})
    return sections


def _answered(db: Session, claim_id: int) -> bool:
    return bool(db.scalar(select(func.count()).select_from(ClaimDecision).where(ClaimDecision.claim_id == claim_id)))


def claims_for(sessions: sessionmaker[Session], tenant_id: str, encounter_id: str) -> list[dict]:
    """The patient's claims for this dictation, the service date nearest the dictation first (none without a patient)."""
    with sessions() as db:
        row = db.get(ClinicalDictationEncounter, encounter_id)
        if row is None or row.tenant_id != tenant_id:
            raise LookupError(encounter_id)
        if not row.member_id:
            return []
        when = (row.created_at or datetime.now(UTC)).date()
        claims = db.scalars(select(Claim).where(Claim.tenant_id == tenant_id, Claim.member_key == row.member_id)).all()
        claims = sorted(claims, key=lambda c: abs((c.service_date - when).days))[:MAX_SUGGESTIONS]
        noted = {d.claim_id for d in db.scalars(select(ClaimDocument).where(
            ClaimDocument.tenant_id == tenant_id, ClaimDocument.doc_type == DOC_TYPE,
            ClaimDocument.claim_id.in_([c.id for c in claims]))).all()} if claims else set()
        return [{"claim_ref": c.claim_ref, "payer": c.payer, "department": c.department,
                 "service_date": c.service_date.isoformat(), "answered": _answered(db, c.id),
                 "has_note": c.id in noted, "linked": row.claim_ref == c.claim_ref} for c in claims]


def link_to_claim(sessions: sessionmaker[Session], tenant_id: str, user: str, encounter_id: str, claim_ref: str) -> dict:
    """Add the approved form to the claim as a clinical note; returns the document and whether it goes with the claim."""
    with sessions() as db:
        row = db.get(ClinicalDictationEncounter, encounter_id)
        if row is None or row.tenant_id != tenant_id:
            raise LookupError(encounter_id)
        if row.status not in (APPROVED, CHECKED):
            raise NotApproved("the doctor has not approved this form yet")
        if is_sandbox(db, tenant_id):  # real notes never go into a synthetic world
            raise SandboxConflict("this tenant holds a synthetic world; link dictations in a real tenant")
        claim = db.scalar(select(Claim).where(Claim.tenant_id == tenant_id, Claim.claim_ref == claim_ref.strip()))
        if claim is None:
            raise ClaimNotFound(claim_ref)
        count = db.scalar(select(func.count()).select_from(ClaimDocument).where(ClaimDocument.claim_id == claim.id)) or 0
        doc_ref = f"DOC-{claim.claim_ref}-D{count + 1}"
        diagnoses = (row.approved_codes_json or {}).get("diagnoses") or []
        sections = note_sections(row.clinical_form_json or {}, diagnoses, doc_ref)
        if not sections:
            raise NotApproved("the form has nothing documented to attach")
        made = (row.approved_at or row.created_at or datetime.now(UTC))
        title = f"Clinical note dictated on {made.date().isoformat() if isinstance(made, datetime) else date.today()}"
        db.add(ClaimDocument(tenant_id=tenant_id, claim_id=claim.id, doc_ref=doc_ref, doc_type=DOC_TYPE, title=title,
                             sections=sections, origin=ORIGIN_UPLOADED))
        attached = not _answered(db, claim.id)
        if attached:
            claim.attachments = list(claim.attachments or []) + [doc_ref]
        row.claim_ref = claim.claim_ref
        db.add(AuditLog(tenant_id=tenant_id, user_id=user, action="dictation_linked", object_type="claim",
                        object_id=claim.claim_ref))
        db.commit()
    return {"claim_ref": claim.claim_ref, "doc_ref": doc_ref, "sections": len(sections), "attached": attached}
