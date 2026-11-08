"""Explicit subject relationships prevent exports or deletions from crossing an organization or another patient.

Legacy shared batch exports, unindexed training uploads and dictation samples need manual reconciliation. They are
reported as coverage gaps, rather than silently omitted while declaring a request fulfilled.
"""

from __future__ import annotations

import re

from sqlalchemy import delete, func, or_, select

from rcm.data.privacy import hash_identifier
from rcm.db.dictation_models import ClinicalDictationEncounter, DictationSample
from rcm.db.models import Batch, MemberEvent, ScoredLine, TrainingRun
from rcm.db.world_models import (
    ApprovalLink,
    Claim,
    ClaimDecision,
    ClaimDocument,
    ClaimItem,
    ClinicianLink,
    Member,
    PriorAuthorization,
    RecoveryChat,
    RecoveryLineState,
    RecoveryPackage,
    RecoveryResolution,
    ReviewerLabel,
    WorkEvent,
)
from rcm.jsonutil import json_safe
from rcm.platform.metering.models import UsageOperation, UsageSubject

BY_CLAIM = (RecoveryResolution, RecoveryLineState, ApprovalLink, ClinicianLink, ReviewerLabel, WorkEvent)
HIDDEN = {"token_hash", "pin_hash"}


def keys(patient_id: str, tenant: str, secret: str) -> tuple[str, str]:
    patient = patient_id.strip()
    return hash_identifier(patient, f"{secret}:{tenant}"), "p:" + hash_identifier(patient, f"{secret}:{tenant}:member")[:32]


def groups(db, tenant: str, member_key: str, history_key: str) -> dict:
    claims = list(db.scalars(select(Claim).where(Claim.tenant_id == tenant, Claim.member_key == member_key)))
    ids, refs = [c.id for c in claims], [c.claim_ref for c in claims]
    packages = list(db.scalars(select(RecoveryPackage).where(RecoveryPackage.tenant_id == tenant,
                                                            RecoveryPackage.claim_ref.in_(refs))))
    result = {"claims": claims, "recovery_packages": packages}
    for child in (ClaimItem, ClaimDecision, ClaimDocument):
        query = select(child).where(child.claim_id.in_(ids))
        if child is ClaimDocument:
            query = query.where(ClaimDocument.tenant_id == tenant)
        result[child.__tablename__] = list(db.scalars(query))
    for related in BY_CLAIM:
        result[related.__tablename__] = list(db.scalars(select(related).where(related.tenant_id == tenant, related.claim_ref.in_(refs))))
    result["recovery_chats"] = list(db.scalars(select(RecoveryChat).where(
        RecoveryChat.tenant_id == tenant, RecoveryChat.package_id.in_([p.id for p in packages]))))
    result["clinical_dictation_encounters"] = list(db.scalars(select(ClinicalDictationEncounter).where(
        ClinicalDictationEncounter.tenant_id == tenant, or_(ClinicalDictationEncounter.member_id == member_key,
                                                           ClinicalDictationEncounter.claim_ref.in_(refs)))))
    for identity in (Member, PriorAuthorization):
        result[identity.__tablename__] = list(db.scalars(select(identity).where(identity.tenant_id == tenant, identity.member_key == member_key)))
    result["member_events"] = list(db.scalars(select(MemberEvent).where(MemberEvent.tenant_id == tenant,
                                                                       MemberEvent.member_key == history_key)))
    result["scored_lines"] = list(db.scalars(select(ScoredLine).where(ScoredLine.tenant_id == tenant,
                                                                       ScoredLine.member_key == history_key)))
    return result


def coverage(db, tenant: str) -> dict:
    return {
        "unindexed_scored_lines": db.scalar(select(func.count()).select_from(ScoredLine).where(
            ScoredLine.tenant_id == tenant, ScoredLine.member_key.is_(None))) or 0,
        "shared_batch_exports": db.scalar(select(func.count()).select_from(Batch).where(
            Batch.tenant_id == tenant, Batch.result_path.is_not(None))) or 0,
        "unindexed_training_files": db.scalar(select(func.count()).select_from(TrainingRun).where(
            TrainingRun.tenant_id == tenant, TrainingRun.file_key.is_not(None))) or 0,
        "unindexed_training_models": db.scalar(select(func.count()).select_from(TrainingRun).where(
            TrainingRun.tenant_id == tenant, TrainingRun.started_at.is_not(None))) or 0,
        "unindexed_dictation_samples": db.scalar(select(func.count()).select_from(DictationSample).where(
            DictationSample.tenant_id == tenant, DictationSample.origin == "uploaded")) or 0,
    }


def export_rows(found: dict) -> dict:
    return {name: [json_safe({c.name: getattr(row, c.name) for c in row.__table__.columns if c.name not in HIDDEN})
                   for row in rows] for name, rows in found.items()}


def file_keys(found: dict, tenant: str) -> list[str]:
    papers = ["papers/" + re.sub(r"[^A-Za-z0-9_.-]", "_", f"{tenant}/{d.doc_ref}") + ".bin"
              for d in found.get("claim_documents", [])]
    audio = [e.audio_s3_key for e in found.get("clinical_dictation_encounters", []) if e.audio_s3_key]
    return sorted(set(papers + audio))


def erase(db, tenant: str, member_key: str, history_key: str, subject_hash: str,
          request_hashes: list[str] | None = None) -> tuple[dict, list[str]]:
    found = groups(db, tenant, member_key, history_key)
    files = file_keys(found, tenant)
    counts = {name: len(rows) for name, rows in found.items()}
    # Children precede their parents, including installations enforcing foreign keys.
    order = ["recovery_chats", "claim_decisions", "claim_items", "claim_documents",
             *(model.__tablename__ for model in BY_CLAIM), "recovery_packages", "clinical_dictation_encounters",
             "claims", "pa_records", "members", "member_events", "scored_lines"]
    for name in order:
        for row in found[name]:
            db.delete(row)
        db.flush()
    if request_hashes:
        db.execute(delete(ScoredLine).where(ScoredLine.tenant_id == tenant, ScoredLine.request_hash.in_(request_hashes)))
    # A shared idempotency response is discarded as a whole; another patient's data is never exported with it.
    operations = db.scalars(select(UsageOperation).where(UsageOperation.tenant_id == tenant,
        UsageOperation.id.in_(select(UsageSubject.operation_id).where(UsageSubject.tenant_id == tenant,
                                                                    UsageSubject.subject_hash == subject_hash))))
    cleared = 0
    for operation in operations:
        if subject_hash in operation.subject_hashes:
            operation.subject_hashes = [s for s in operation.subject_hashes if s != subject_hash]
            operation.response_ciphertext = None
            operation.response_redacted = True
            cleared += 1
    counts["retry_responses_cleared"] = cleared
    db.execute(delete(UsageSubject).where(UsageSubject.tenant_id == tenant, UsageSubject.subject_hash == subject_hash))
    return counts, files
