"""Tables of the knowledge base and of the claims world, filled either by the synthetic world or by real uploads.

One schema, two fillers: `rcm.world.synthetic` writes a coherent simulated world into a sandbox tenant, and the admin
API (`rcm.api.kb_routes`) writes a real tenant's contracts, payer settings and regulations. Every row carries `origin`:

* `synthetic` — generated (only ever in a sandbox tenant; a real tenant's agent never sees it);
* `uploaded`  — supplied by the tenant's admin;
* `official`  — published text (NPHIES, CHI), shared by every tenant;
* `curated`   — written by the team from official sources (for example a summary of the CHI prior-auth framework).

The answer key of the synthetic world (which denial is winnable and why) is NOT stored here: it lives in the world's
case-bank file, where no tool of the recovery agent can read it.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from rcm.db.crypto import EncryptedJSON
from rcm.db.models import Base

ORIGIN_SYNTHETIC, ORIGIN_UPLOADED, ORIGIN_OFFICIAL, ORIGIN_CURATED = "synthetic", "uploaded", "official", "curated"
ORIGINS = (ORIGIN_SYNTHETIC, ORIGIN_UPLOADED, ORIGIN_OFFICIAL, ORIGIN_CURATED)


def _now() -> datetime:
    return datetime.now(UTC)


# ---- knowledge base ------------------------------------------------------------------------------------------------
class PayerSetting(Base):
    """What the tenant knows about one payer: prior-auth threshold, submission and resubmission windows, notes."""

    __tablename__ = "kb_payers"
    __table_args__ = (UniqueConstraint("tenant_id", "payer", name="uq_kb_payer"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    payer: Mapped[str] = mapped_column(String(200))  # canonical payer name, as `normalize_payer` writes it
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    origin: Mapped[str] = mapped_column(String(16))
    updated_by: Mapped[str] = mapped_column(String(100))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Contract(Base):
    """A provider-payer contract. `terms` holds the machine-readable part (windows, thresholds, exclusions, documents)."""

    __tablename__ = "kb_contracts"
    __table_args__ = (UniqueConstraint("tenant_id", "reference", name="uq_kb_contract"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    payer: Mapped[str] = mapped_column(String(200), index=True)
    reference: Mapped[str] = mapped_column(String(100))  # e.g. CT-BUPA-2025; evidence ids use it
    title: Mapped[str] = mapped_column(String(300))
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    terms: Mapped[dict] = mapped_column(JSON, default=dict)
    origin: Mapped[str] = mapped_column(String(16))
    world_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ContractPrice(Base):
    __tablename__ = "kb_contract_prices"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    contract_id: Mapped[int] = mapped_column(ForeignKey("kb_contracts.id"), index=True)
    service_code: Mapped[str] = mapped_column(String(64), index=True)
    service_name: Mapped[str | None] = mapped_column(String(300), nullable=True)
    price: Mapped[float] = mapped_column(Float)
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)


class ContractClause(Base):
    """One clause of a contract, citable as `clause:<contract reference>#<ref>`."""

    __tablename__ = "kb_contract_clauses"
    __table_args__ = (UniqueConstraint("contract_id", "ref", name="uq_kb_clause"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    contract_id: Mapped[int] = mapped_column(ForeignKey("kb_contracts.id"), index=True)
    ref: Mapped[str] = mapped_column(String(32))  # e.g. "5.2"
    topic: Mapped[str] = mapped_column(String(32))  # pricing | authorization | submission | resubmission | coverage | documents | emergency | general
    title: Mapped[str] = mapped_column(String(300))
    text_en: Mapped[str] = mapped_column(Text)
    text_ar: Mapped[str | None] = mapped_column(Text, nullable=True)
    meaning: Mapped[dict] = mapped_column(JSON, default=dict)  # the structured fact the clause states, when it has one


class RegulationSection(Base):
    """A section of a regulation or standard (NPHIES, CHI), citable as `reg:<source>#<ref>`. tenant_id NULL = shared."""

    __tablename__ = "kb_regulation_sections"
    __table_args__ = (UniqueConstraint("tenant_id", "source", "ref", name="uq_kb_regulation"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    source: Mapped[str] = mapped_column(String(64))  # e.g. NPHIES-IG, NPHIES-REASONS, CHI-PA
    ref: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(300))
    text: Mapped[str] = mapped_column(Text)
    text_ar: Mapped[str | None] = mapped_column(Text, nullable=True)
    url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    origin: Mapped[str] = mapped_column(String(16))


# ---- the claims world ----------------------------------------------------------------------------------------------
class Member(Base):
    """A covered member: only a keyed hash, the payer, the policy class and the coverage dates."""

    __tablename__ = "members"
    __table_args__ = (UniqueConstraint("tenant_id", "member_key", "payer", name="uq_member"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    member_key: Mapped[str] = mapped_column(String(64), index=True)
    payer: Mapped[str] = mapped_column(String(200))
    policy_class: Mapped[str | None] = mapped_column(String(32), nullable=True)
    policy_start: Mapped[date] = mapped_column(Date)
    policy_end: Mapped[date] = mapped_column(Date)
    origin: Mapped[str] = mapped_column(String(16))
    world_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class PriorAuthorization(Base):
    """One service of a prior authorization (an approval can cover several services under one reference)."""

    __tablename__ = "pa_records"
    __table_args__ = (UniqueConstraint("tenant_id", "pa_ref", "service_code", name="uq_pa_service"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    pa_ref: Mapped[str] = mapped_column(String(64))
    member_key: Mapped[str] = mapped_column(String(64), index=True)
    payer: Mapped[str] = mapped_column(String(200))
    service_code: Mapped[str] = mapped_column(String(64))
    requested_qty: Mapped[float] = mapped_column(Float)
    approved_qty: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(16))  # approved | partial | rejected
    decided_on: Mapped[date] = mapped_column(Date)
    valid_until: Mapped[date] = mapped_column(Date)
    origin: Mapped[str] = mapped_column(String(16))
    world_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class Claim(Base):
    """A claim as submitted (NPHIES-like). Immutable once submitted; a resubmission is a new claim with `related_ref`."""

    __tablename__ = "claims"
    __table_args__ = (UniqueConstraint("tenant_id", "claim_ref", name="uq_claim_ref"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    claim_ref: Mapped[str] = mapped_column(String(64))
    related_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)  # the original, for a resubmission ("prior")
    member_key: Mapped[str] = mapped_column(String(64), index=True)
    payer: Mapped[str] = mapped_column(String(200), index=True)
    encounter_type: Mapped[str] = mapped_column(String(32))  # outpatient | emergency | inpatient
    department: Mapped[str | None] = mapped_column(String(200), nullable=True)
    service_date: Mapped[date] = mapped_column(Date)
    submitted_on: Mapped[date] = mapped_column(Date)
    # False when the hospital's sheet gave no submission date and `submitted_on` only stands in (the service date):
    # nothing may then be said about when the claim was filed
    submission_known: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    diagnoses: Mapped[list] = mapped_column(EncryptedJSON, default=list)  # encrypted when RCM_DATA_KEY is set
    pa_refs: Mapped[list] = mapped_column(JSON, default=list)  # approvals referenced on the claim
    attachments: Mapped[list] = mapped_column(JSON, default=list)  # document refs sent with the claim
    origin: Mapped[str] = mapped_column(String(16))
    world_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    # the branch the claim was uploaded for (rcm.admin.branches); None = the whole hospital
    site_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # the hospital's own numbers for the patient and the visit ({"mrn", "visit"}), encrypted: shown only to the hospital
    # (pull lists, fill sheets, matching papers); never a name or a national ID
    identifiers: Mapped[dict | None] = mapped_column(EncryptedJSON, nullable=True)


class ClaimItem(Base):
    __tablename__ = "claim_items"
    __table_args__ = (UniqueConstraint("claim_id", "seq", name="uq_claim_item"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    claim_id: Mapped[int] = mapped_column(ForeignKey("claims.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    service_code: Mapped[str] = mapped_column(String(64))
    service_name: Mapped[str | None] = mapped_column(String(300), nullable=True)
    service_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    quantity: Mapped[float] = mapped_column(Float)
    unit_price: Mapped[float] = mapped_column(Float)
    amount: Mapped[float] = mapped_column(Float)
    invoice_no: Mapped[str] = mapped_column(String(64))
    sbs_code: Mapped[str | None] = mapped_column(String(16), nullable=True)  # the standard code sent to NPHIES, when known
    # what the specialty paths read when the sheet has it: days_supply (pharmacy), tooth / surface (dental), admission /
    # discharge dates (inpatient days); never clinical text
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class ClaimDecision(Base):
    """The payer's decision on one item in one round (round 1 = the original adjudication)."""

    __tablename__ = "claim_decisions"
    __table_args__ = (UniqueConstraint("claim_id", "round", "item_seq", name="uq_claim_decision"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    claim_id: Mapped[int] = mapped_column(ForeignKey("claims.id"), index=True)
    round: Mapped[int] = mapped_column(Integer, default=1)
    item_seq: Mapped[int] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(16))  # approved | partial | denied
    approved_qty: Mapped[float | None] = mapped_column(Float, nullable=True)
    approved_amount: Mapped[float] = mapped_column(Float)
    reason_codes: Mapped[list] = mapped_column(JSON, default=list)
    remark: Mapped[str | None] = mapped_column(Text, nullable=True)
    info_request: Mapped[str | None] = mapped_column(Text, nullable=True)  # what the payer asked for (NPHIES CommunicationRequest)
    decided_on: Mapped[date] = mapped_column(Date)
    # Actual receipt at the provider, not the date a historical file was uploaded.
    received_on: Mapped[date | None] = mapped_column(Date, nullable=True)


class ClaimPayment(Base):
    """Money a payer actually transferred for a claim: one line (`detail`) of an NPHIES PaymentReconciliation.

    Cash is not adjudication: a ClaimDecision says what the payer accepted, this row says what it paid, so the two
    money states never mix. NPHIES pays per claim, not per item, so the row belongs to the claim. It is keyed by
    `claim_ref` (not the claim's id) so a claims sheet uploaded again keeps its payments; it holds no patient data.
    """

    __tablename__ = "claim_payments"
    __table_args__ = (UniqueConstraint("tenant_id", "reconciliation_ref", "line", name="uq_claim_payment"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    claim_ref: Mapped[str] = mapped_column(String(64), index=True)
    reconciliation_ref: Mapped[str] = mapped_column(String(64))  # the PaymentReconciliation's identifier
    line: Mapped[str] = mapped_column(String(64))  # the detail's own identifier, else its position in the message
    kind: Mapped[str] = mapped_column(String(32))  # payment | adjustment | advance (FHIR payment-type)
    amount: Mapped[float] = mapped_column(Float)  # what reached the provider for this claim, after NPHIES's fees
    components: Mapped[dict] = mapped_column(JSON, default=dict)  # NPHIES's split: payment, early_fee, nphies_fee ...
    paid_on: Mapped[date] = mapped_column(Date)
    response_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)  # the ClaimResponse it pays
    payment_ref: Mapped[str | None] = mapped_column(String(100), nullable=True)  # the transfer's reference
    origin: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ClaimDocument(Base):
    """A clinical or administrative document the provider holds for a claim, split into citable sections."""

    __tablename__ = "claim_documents"
    __table_args__ = (UniqueConstraint("tenant_id", "doc_ref", name="uq_claim_document"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    claim_id: Mapped[int] = mapped_column(ForeignKey("claims.id"), index=True)
    doc_ref: Mapped[str] = mapped_column(String(64))
    doc_type: Mapped[str] = mapped_column(String(48))  # clinical_note | radiology_request | treatment_plan | consultant_report | lab_result
    title: Mapped[str] = mapped_column(String(300))
    sections: Mapped[list] = mapped_column(EncryptedJSON, default=list)  # [{"ref", "heading", "text"}], encrypted with a key
    origin: Mapped[str] = mapped_column(String(16))


# ---- recovery work ----------------------------------------------------------------------------------------------------
class RecoveryResolution(Base):
    """Stage 2 of the two-stage intake (rcm.recovery_agent.sufficiency): what the agent made of the one paper a person
    uploaded for a denied item. `body` holds the quotes, what is missing, the justification or the documentation query
    and the NPHIES message, and is encrypted (the quotes are clinical text). Never written for a synthetic tenant."""

    __tablename__ = "recovery_resolutions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    claim_ref: Mapped[str] = mapped_column(String(64), index=True)
    item_seq: Mapped[int] = mapped_column(Integer)
    doc_type: Mapped[str] = mapped_column(String(40))
    doc_ref: Mapped[str | None] = mapped_column(String(80), nullable=True)
    sufficient: Mapped[bool] = mapped_column(default=False)
    body: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class RecoveryLineState(Base):
    """What people decided about a denied line outside a package: written off (the manager approved the write-off
    basket) or transferred to patient accounts (the payer will never pay, e.g. a limit exhausted). One row per line; the
    reason is the agent's own words at the time, so a later change of the rules does not rewrite history."""

    __tablename__ = "recovery_line_states"
    __table_args__ = (UniqueConstraint("tenant_id", "claim_ref", "item_seq", name="uq_recovery_line_state"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    claim_ref: Mapped[str] = mapped_column(String(64))
    item_seq: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(24))  # written_off | patient_collection
    reason: Mapped[str] = mapped_column(Text, default="")
    owner: Mapped[str | None] = mapped_column(String(24), nullable=True)  # where it started (rcm.recovery_agent.triage)
    amount: Mapped[float] = mapped_column(Float, default=0.0)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ApprovalLink(Base):
    """A person's confirmation that an approval found near the service date (issued up to two days after it, e.g. after
    midnight for an emergency visit) belongs to this denied line (docs/services/recovery.md, C7). The agent never links
    such an approval by itself."""

    __tablename__ = "approval_links"
    __table_args__ = (UniqueConstraint("tenant_id", "claim_ref", "item_seq", "pa_ref", name="uq_approval_link"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    claim_ref: Mapped[str] = mapped_column(String(64))
    item_seq: Mapped[int] = mapped_column(Integer)
    pa_ref: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class UploadProfile(Base):
    """How one source's sheet maps to Teriaq's fields (rcm.claims.mapping): the columns of, say, "the Waseel rejection
    sheet", saved the first time a person confirms them so the same layout loads with no question next time."""

    __tablename__ = "upload_profiles"
    __table_args__ = (UniqueConstraint("tenant_id", "kind", "signature", name="uq_upload_profile"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(24))  # claims | approvals | coverage | remittance
    name: Mapped[str] = mapped_column(String(120))
    signature: Mapped[str] = mapped_column(String(64))  # a hash of the normalized header
    mapping: Mapped[dict] = mapped_column(JSON, default=dict)  # {our field: their column} + {"date_order": "DMY"}
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Clinician(Base):
    """A treating doctor the claims physician sends questions to (docs/services/recovery.md, C44), added the first time
    a link is sent for them. The contact is encrypted; nothing about a patient is kept here."""

    __tablename__ = "clinicians"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(200))
    department: Mapped[str | None] = mapped_column(String(200), nullable=True)
    contact: Mapped[dict | None] = mapped_column(EncryptedJSON, nullable=True)  # {"phone", "email"}
    channel: Mapped[str] = mapped_column(String(16), default="copy")  # copy (by hand) | whatsapp | sms | email, later
    active: Mapped[bool] = mapped_column(default=True)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ClinicianLink(Base):
    """One question to a treating doctor about one denied line, answered from a link with a PIN and no sign-in (C9, C35,
    C43). Only HMACs of the token and the PIN are kept; what the doctor sees (`card`) and answers (`answer`, with the
    addendum built from it) are encrypted. status: open -> answered -> used (the claims physician took the addendum)
    or closed (the doctor said it was not assessed and the physician confirmed the denial); or expired / revoked /
    locked (five wrong PINs)."""

    __tablename__ = "clinician_links"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    claim_ref: Mapped[str] = mapped_column(String(64), index=True)
    item_seq: Mapped[int] = mapped_column(Integer)
    clinician_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    pin_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="open")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    card: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)
    answer: Mapped[dict | None] = mapped_column(EncryptedJSON, nullable=True)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CriteriaCard(Base):
    """A medical-necessity criteria card (C31): one service family, the criteria that show a service of it was needed,
    each with what counts as evidence and its source. Shared (`tenant_id` None: Teriaq's library, written by a clinician
    in our own words) or an organization's own. Versions are drafted, approved by a named clinician and activated."""

    __tablename__ = "criteria_cards"
    __table_args__ = (UniqueConstraint("tenant_id", "key", name="uq_criteria_card"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    key: Mapped[str] = mapped_column(String(64))
    title_en: Mapped[str] = mapped_column(String(200))
    title_ar: Mapped[str] = mapped_column(String(200))
    # how a denied line finds its card (C32): the service's kind, SBS blocks, words of its name, diagnoses
    match: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class CriteriaCardVersion(Base):
    """One version of a card: draft -> approved (a clinician named as its reviewer) -> active; a newer active version
    retires the older one. Only an active version is used for what the hospital sees."""

    __tablename__ = "criteria_card_versions"
    __table_args__ = (UniqueConstraint("card_id", "number", name="uq_criteria_card_version"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    card_id: Mapped[int] = mapped_column(ForeignKey("criteria_cards.id"), index=True)
    number: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(16), default="draft")
    body: Mapped[dict] = mapped_column(JSON, default=dict)  # {"criteria": [...], "groups": [[...]], "sources": [...]}
    author: Mapped[str] = mapped_column(String(100))
    clinical_reviewer: Mapped[str | None] = mapped_column(String(200), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class PayerCriterion(Base):
    """A payer's own condition on a card, added by the organization's claims physician from what the payer wrote
    (a remark, a letter, a circular), with that source (C36): "BUPA: vitamin D only with osteoporosis, CKD ...". A
    diagnosis condition is checked against the claim's codes; any other kind is shown for the physician to check."""

    __tablename__ = "payer_criteria"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    card_key: Mapped[str] = mapped_column(String(64))
    payer: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(24))  # diagnosis | note
    text: Mapped[str] = mapped_column(Text)
    codes: Mapped[list] = mapped_column(JSON, default=list)  # ICD-10-AM prefixes, for a diagnosis condition
    source: Mapped[str] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(default=True)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ReviewerLabel(Base):
    """The claims physician's verdict on a line the clinical reviewer read, beside the reviewer's own (C51, C38): the
    labelled set the reviewer is measured on before anything it drafts is shown as its own."""

    __tablename__ = "reviewer_labels"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    claim_ref: Mapped[str] = mapped_column(String(64))
    item_seq: Mapped[int] = mapped_column(Integer)
    reviewer_verdict: Mapped[str] = mapped_column(String(16))  # appeal_ready | ask_doctor | valid_denial
    physician_verdict: Mapped[str] = mapped_column(String(16))  # agree | ask | valid
    card: Mapped[str | None] = mapped_column(String(80), nullable=True)  # key@version
    read_by: Mapped[str] = mapped_column(String(64), default="rules")
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class RecoveryPackage(Base):
    """What the recovery agent prepared for one claim and round, and what people did with it.

    status: draft (the agent's proposal) -> approved (a person checked it, maybe edited the letters) -> sent; or rejected;
    a newer draft for the same claim and round supersedes an older one. `body` holds the package (actions, letters,
    citations, tasks, corrections) and the evidence it was built from, so an edited letter can be checked again.
    """

    __tablename__ = "recovery_packages"
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    __mapper_args__ = {"version_id_col": version}
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    claim_ref: Mapped[str] = mapped_column(String(64), index=True)
    round: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(16), default="draft")
    agent: Mapped[str] = mapped_column(String(64))
    payer: Mapped[str] = mapped_column(String(200))
    at_stake: Mapped[float] = mapped_column(Float, default=0.0)
    priority: Mapped[float] = mapped_column(Float, default=0.0)  # expected recovery in SAR
    deadline: Mapped[date | None] = mapped_column(Date, nullable=True)
    sending: Mapped[bool] = mapped_column(default=False)  # does it send anything to the payer
    body: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    reviewed_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_on: Mapped[date | None] = mapped_column(Date, nullable=True)


class RecoveryChat(Base):
    """One message of the conversation with the agent about a package (backlog 16): the person's words and the agent's
    answer, with the letter it proposes (`proposal`, applied only when the person accepts it, after the verifier)."""

    __tablename__ = "recovery_chats"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    package_id: Mapped[int] = mapped_column(Integer, index=True)
    role: Mapped[str] = mapped_column(String(8))  # person | agent
    body: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)  # {"text", "kind", "proposal", "evidence", ...}
    status: Mapped[str] = mapped_column(String(16), default="done")  # done | working | proposed | applied | dismissed | failed
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class StyleGuide(Base):
    """An organization's way of writing to payers (backlog 16, C19), versioned like a criteria card: draft (written by
    the administrator, or proposed from the letters people edited) -> active (the administrator's decision)."""

    __tablename__ = "style_guides"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    number: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft | active | retired
    body: Mapped[dict] = mapped_column(JSON, default=dict)  # {"salutation_*", "closing_*", "drop": [...], "payers": {...}}
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    activated_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BenefitTable(Base):
    """A payer's table of benefits for one policy class, uploaded by the organization (C20): the limits that coverage
    denials (CV-3-x, CV-1-8) are read against."""

    __tablename__ = "benefit_tables"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    payer: Mapped[str] = mapped_column(String(100))
    policy_class: Mapped[str] = mapped_column(String(64))
    rows: Mapped[list] = mapped_column(JSON, default=list)  # [{"benefit", "limit", "unit", "period", "note"}]
    source: Mapped[str] = mapped_column(String(300), default="")
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class WorkEvent(Base):
    """When a person opened a line or approved its package (C12, C47): times and ids only, no patient data, to measure
    staff hours per recovered riyal."""

    __tablename__ = "work_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    user_id: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(16))  # opened | approved | sent
    claim_ref: Mapped[str] = mapped_column(String(64), index=True)
    item_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class CodeMapping(Base):
    """A tenant's internal service code and the standard code(s) it is billed with: proposed by the matcher (and
    optionally a language model), decided by a person. A decision is never overwritten by a later suggestion."""

    __tablename__ = "code_mappings"
    __table_args__ = (UniqueConstraint("tenant_id", "system", "internal_code", name="uq_code_mapping"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    system: Mapped[str] = mapped_column(String(16), default="SBS")
    internal_code: Mapped[str] = mapped_column(String(64))
    internal_name: Mapped[str] = mapped_column(String(300))
    category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lines: Mapped[int] = mapped_column(Integer, default=0)  # how often the hospital bills it, to review the biggest first
    status: Mapped[str] = mapped_column(String(16), default="suggested")  # suggested | confirmed | rejected | unmatched
    standard_codes: Mapped[list] = mapped_column(JSON, default=list)
    confidence: Mapped[str | None] = mapped_column(String(8), nullable=True)  # high | medium | low | none
    method: Mapped[str] = mapped_column(String(16), default="matcher")  # matcher | llm | person
    candidates: Mapped[list] = mapped_column(JSON, default=list)  # the ranked candidates shown to the reviewer
    updated_by: Mapped[str] = mapped_column(String(100))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
