"""Tables of the dictation product: the encounters a doctor dictated and the labelled samples used to measure it.

Clinical content (the transcription, the form, the codes found in it, the necessity note) is `EncryptedJSON`, like the
claims tables: with `RCM_DATA_KEY` set it is stored encrypted and read back transparently. `member_id` holds the
per-tenant HMAC of the patient id, never the id; the audio itself is an object in storage (S3 on EC2) named by
`audio_s3_key`. Column names follow the product spec (encounter_id, member_id, provider_id, payer_id, ...).
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, Float, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from rcm.db.crypto import EncryptedJSON
from rcm.db.models import Base

PROCESSING, FAILED, DRAFT, APPROVED, CHECKED = "processing", "failed", "draft", "approved", "checked"
STATUSES = (PROCESSING, FAILED, DRAFT, APPROVED, CHECKED)


def _now() -> datetime:
    return datetime.now(UTC)


class ClinicalDictationEncounter(Base):
    __tablename__ = "clinical_dictation_encounters"
    encounter_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    member_id: Mapped[str | None] = mapped_column(String(80), nullable=True)  # HMAC(secret:tenant, patient id)
    provider_id: Mapped[str | None] = mapped_column(String(100), nullable=True)  # the doctor (staff id), not a patient
    payer_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    department: Mapped[str | None] = mapped_column(String(200), nullable=True)
    audio_s3_key: Mapped[str | None] = mapped_column(String(300), nullable=True)
    language: Mapped[str | None] = mapped_column(String(8), nullable=True)
    duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    raw_transcription: Mapped[dict | None] = mapped_column(EncryptedJSON, nullable=True)  # {"text": ...}
    clinical_form_json: Mapped[dict | None] = mapped_column(EncryptedJSON, nullable=True)
    verification_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # flags and gaps (no clinical text)
    suggested_diagnoses_json: Mapped[list | None] = mapped_column(EncryptedJSON, nullable=True)
    suggested_procedures_json: Mapped[list | None] = mapped_column(EncryptedJSON, nullable=True)
    approved_codes_json: Mapped[dict | None] = mapped_column(EncryptedJSON, nullable=True)
    check_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # the pre-submission check (lights, risk)
    status: Mapped[str] = mapped_column(String(16), default=DRAFT)
    denial_risk_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    recovery_appeal_text: Mapped[dict | None] = mapped_column(EncryptedJSON, nullable=True)  # the necessity note draft
    structured_by: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    approved_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    claim_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)  # the claim its note joined (rcm.dictation.link)


class DictationSample(Base):
    """A dictation with the form and codes a person wrote for it: the measuring set (`ml/evaluate_dictation.py`)."""

    __tablename__ = "dictation_samples"
    __table_args__ = (UniqueConstraint("tenant_id", "ref", name="uq_dictation_sample"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    ref: Mapped[str] = mapped_column(String(100))
    origin: Mapped[str] = mapped_column(String(16))  # synthetic | uploaded
    transcript: Mapped[dict] = mapped_column(EncryptedJSON)  # {"text": ...}
    gold_form: Mapped[dict | None] = mapped_column(EncryptedJSON, nullable=True)
    checks: Mapped[dict] = mapped_column(EncryptedJSON)  # documented / missing sections, facts, icd, procedures
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
