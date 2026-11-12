"""Database tables. Only hashes, flags and probabilities are stored; never raw ids, text or names."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Tenant(Base):
    __tablename__ = "tenants"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    config_json: Mapped[dict] = mapped_column(JSON, default=dict)
    # the kind of organization (docs/ARCHITECTURE.md, "Access model"): hospital | medical_complex | clinic | lab | radiology | group | other
    kind: Mapped[str] = mapped_column(String(24), default="hospital", server_default="hospital")


class PlatformSetting(Base):
    """A setting of Teriaq's own (the owner console), such as the price book: one JSON value per key."""

    __tablename__ = "platform_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_by: Mapped[str] = mapped_column(String(100), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class Batch(Base):
    __tablename__ = "batches"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="queued")
    filename: Mapped[str] = mapped_column(String(255))
    rows_total: Mapped[int] = mapped_column(Integer, default=0)
    rows_done: Mapped[int] = mapped_column(Integer, default=0)
    rows_failed: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    model_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rules_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    result_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    lang: Mapped[str] = mapped_column(String(2), default="en", server_default="en")
    # "audit": a file before submission (the Auditor). "adjudicated": a file with the payer's answers (Intelligence, Recovery).
    kind: Mapped[str] = mapped_column(String(16), default="audit", server_default="audit")
    # the branch the file was uploaded for (rcm.admin.branches); None = the whole hospital
    site_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)


class ScoredLine(Base):
    __tablename__ = "scored_lines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str | None] = mapped_column(ForeignKey("batches.id"), nullable=True, index=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    # Tenant-keyed patient link for verified subject rights; never a raw patient identifier.
    member_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    request_hash: Mapped[str] = mapped_column(String(64), index=True)
    line_hash: Mapped[str] = mapped_column(String(64), index=True)
    light: Mapped[str] = mapped_column(String(8))
    p_cut: Mapped[float | None] = mapped_column(Float, nullable=True)
    p_reject: Mapped[float | None] = mapped_column(Float, nullable=True)
    model_used: Mapped[str | None] = mapped_column(String(16), nullable=True)
    clinical_quality: Mapped[str | None] = mapped_column(String(16), nullable=True)
    rules_fired_ids: Mapped[list] = mapped_column(JSON, default=list)
    model_version: Mapped[str] = mapped_column(String(64))
    has_icd: Mapped[bool] = mapped_column(Boolean, default=False)
    has_text: Mapped[bool] = mapped_column(Boolean, default=False)
    has_age: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class UnseenName(Base):
    """Payer, department or service names the model did not know. Reference data, not patient data.

    This is the review queue: an operator decides whether each name is a typo, a new name to add to
    the aliases, or a genuinely new service. Counts are lines, so the most frequent come first.
    """

    __tablename__ = "unseen_names"
    __table_args__ = (UniqueConstraint("tenant_id", "field", "name", name="uq_unseen_name"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    field: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(200))
    lines: Mapped[int] = mapped_column(Integer, default=0)
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class NameAlias(Base):
    """An operator's decision: this name, as the tenant writes it, means that known name.

    `source_key` is the normalized form of the name (see rcm.data.name_mapping.normalize_key), so one
    alias covers every spelling that differs only in case, spacing, punctuation or Arabic letter variant.
    Reference data, not patient data.
    """

    __tablename__ = "name_aliases"
    __table_args__ = (UniqueConstraint("tenant_id", "field", "source_key", name="uq_name_alias"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    field: Mapped[str] = mapped_column(String(16))
    source_key: Mapped[str] = mapped_column(String(200))
    source_name: Mapped[str] = mapped_column(String(200))  # as first entered, shown back to the operator
    target: Mapped[str] = mapped_column(String(200))
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AdviceCache(Base):
    """Verified advice wording, keyed by the hash of its evidence. Holds no patient data (see rcm.advice.evidence)."""

    __tablename__ = "advice_cache"
    __table_args__ = (UniqueConstraint("tenant_id", "signature", name="uq_advice_signature"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    signature: Mapped[str] = mapped_column(String(64))
    lang: Mapped[str] = mapped_column(String(2))
    model: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class NameTranslation(Base):
    """Arabic form of a payer, department, service or category name. Reference data, shared by every tenant."""

    __tablename__ = "name_translations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(300), unique=True, index=True)  # normalize_key of the English name
    source: Mapped[str] = mapped_column(String(300))
    text: Mapped[str] = mapped_column(String(300))
    origin: Mapped[str] = mapped_column(String(16), default="machine")  # "machine" or "manual" (an operator's correction)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class RecoveryCase(Base):
    """What the team did about one denied request and reason. The history that later shows which appeals work.

    `case_key` is a keyed hash of the request number, the reason group and the CHI code, so a re-upload of the same
    denial lands on the same row. No patient data: only the payer, the reason group and the amount.
    """

    __tablename__ = "recovery_cases"
    __table_args__ = (UniqueConstraint("tenant_id", "case_key", name="uq_recovery_case"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    case_key: Mapped[str] = mapped_column(String(64))
    payer: Mapped[str | None] = mapped_column(String(200), nullable=True)
    reason_group: Mapped[str | None] = mapped_column(String(32), nullable=True)
    amount_at_stake: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="open")
    recovered_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    updated_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class RuleRecord(Base):
    """One rule of one tenant. Its content lives in versions; national and payer packs are seeded per tenant, because a
    rule's measured precision (and so whether it should be active) depends on the tenant's own history."""

    __tablename__ = "rules"
    __table_args__ = (UniqueConstraint("tenant_id", "key", name="uq_rule_key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    key: Mapped[str] = mapped_column(String(64))  # the rule id, e.g. AD-DUP-SERVICE-IN-REQUEST
    pack: Mapped[str] = mapped_column(String(16))  # national | payer | learned | custom
    source: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class RuleVersionRecord(Base):
    """A definition of a rule (frozen once measured) and where it is in its lifecycle.

    status: draft -> measured -> approved -> active (-> paused -> active), or retired. At most one version of a rule is
    active or paused at a time; activating a version retires the one that served before it.
    """

    __tablename__ = "rule_versions"
    __table_args__ = (UniqueConstraint("rule_id", "number", name="uq_rule_version"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_id: Mapped[int] = mapped_column(ForeignKey("rules.id"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    definition: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="draft")
    stats: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # the last measurement on history
    measure_state: Mapped[str | None] = mapped_column(String(16), nullable=True)  # running | done | failed
    measure_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    measured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RuleEventRecord(Base):
    """The audit trail of the rules: who did what to which version, and when. Its newest id is the tenant's rule revision."""

    __tablename__ = "rule_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    rule_key: Mapped[str] = mapped_column(String(64))
    version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    action: Mapped[str] = mapped_column(String(32))
    user_id: Mapped[str] = mapped_column(String(100))
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Feedback(Base):
    __tablename__ = "feedback"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    line_hash: Mapped[str] = mapped_column(String(64), index=True)
    first_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    final_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    final_approved_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    user_id: Mapped[str] = mapped_column(String(100))
    action: Mapped[str] = mapped_column(String(64))
    object_type: Mapped[str] = mapped_column(String(32))
    object_id: Mapped[str] = mapped_column(String(64))
    ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # context (a reason, a mode); never patient data


class UserAccount(Base):
    """A person who signs in to the web app with a name and a password. Only a scrypt hash of the password is kept.

    The name is unique across tenants, so signing in needs no hospital code; the account says which tenant it works in
    and with which role. An admin signs in through the separate admin console (`console` "admin" in the token)."""

    __tablename__ = "user_accounts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)  # lower case
    display_name: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(16), default="operator")
    password_hash: Mapped[str] = mapped_column(String(255))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    email: Mapped[str | None] = mapped_column(String(200), nullable=True)  # for subscription notices to admins
    # the tenant's services this person may use; None = all of them (the hospital admin decides)
    services: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # the hospital's branches (Site ids) this person works at; None = all of them (their network ranges apply)
    sites: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # the person's role in each service (docs/ARCHITECTURE.md, "Access model"), e.g. {"recovery": "preparer"}; a service missing from
    # the map is not theirs. None: the account predates service roles (its `role` and `services` decide)
    service_roles: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # the payers this person works in Denial Recovery (a payer desk); None = all of them, a filter, not a permission
    payers: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # the departments a claims physician works (their desk); None = all of them, a filter, not a permission
    departments: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # two-step sign-in (rcm.admin.mfa): the authenticator secret sealed with a key from the hash secret, one waiting for
    # its first code during set-up, the last time step used (no code is accepted twice), HMACs of the recovery codes
    mfa_secret: Mapped[str | None] = mapped_column(Text, nullable=True)
    mfa_pending: Mapped[str | None] = mapped_column(Text, nullable=True)
    mfa_last_step: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mfa_enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    mfa_recovery: Mapped[list | None] = mapped_column(JSON, nullable=True)


class Subscription(Base):
    """One service a tenant pays for, between two dates (set in the owner console; docs/ARCHITECTURE.md).

    A tenant with no rows here is a legacy / development tenant: its services come from `tenants.config_json`. Once it
    has rows, only these count: scheduled before `starts_on`, active (or trial) to `ends_on`, read-only for
    `grace_days` after it, then expired; `suspended_at` stops it at once."""

    __tablename__ = "subscriptions"
    __table_args__ = (UniqueConstraint("tenant_id", "service", name="uq_subscription_service"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    service: Mapped[str] = mapped_column(String(32))
    plan: Mapped[str] = mapped_column(String(16), default="standard")  # trial | standard | enterprise
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date] = mapped_column(Date)
    grace_days: Mapped[int] = mapped_column(Integer, default=14)
    seats: Mapped[int | None] = mapped_column(Integer, nullable=True)  # people who may use it; None = no limit
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[str] = mapped_column(String(300), default="")  # the contract or invoice reference
    updated_by: Mapped[str] = mapped_column(String(100), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)
    # how many branches it covers (None = all of them) and which, as the customer's admin chose (docs/ARCHITECTURE.md, "Access model")
    sites_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    site_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # the contract: the agreed price per month for this service (all its branches), and how it is paid
    monthly_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    billing: Mapped[str | None] = mapped_column(String(8), nullable=True)  # monthly | annual


class SubscriptionNotice(Base):
    """A reminder already sent (so each one goes once per subscription end date)."""

    __tablename__ = "subscription_notices"
    __table_args__ = (UniqueConstraint("tenant_id", "service", "kind", "ends_on", name="uq_subscription_notice"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    service: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(16))  # d30 | d14 | d7 | d1 | grace | expired
    ends_on: Mapped[date] = mapped_column(Date)
    recipients: Mapped[int] = mapped_column(Integer, default=0)  # how many addresses, never the addresses
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DemoInvite(Base):
    """A demo key the admin gives a prospect after the introductory meeting: it opens the synthetic demo tenant
    (settings.demo_tenant) until it expires or is revoked. Only an HMAC of the key is kept; the key is shown once.
    The name, organisation and e-mail are the prospect's business contact, never patient data."""

    __tablename__ = "demo_invites"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)  # the admin's tenant, which manages the key
    name: Mapped[str] = mapped_column(String(100))
    organization: Mapped[str] = mapped_column(String(150), default="")
    email: Mapped[str] = mapped_column(String(200), default="")
    prefix: Mapped[str] = mapped_column(String(16))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    uses: Mapped[int] = mapped_column(Integer, default=0)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TrialFile(Base):
    """A file a prospect uploaded in their own trial space (tenant `trial-<demo key id>`, rcm.api.demo_trials): the
    original is kept encrypted in the deployment's file store so the owner can download it after the trial. Only a
    trial space keeps originals; every other tenant's uploads are still deleted after processing."""

    __tablename__ = "trial_files"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    invite_id: Mapped[int] = mapped_column(Integer, index=True)
    service: Mapped[str] = mapped_column(String(32))
    path: Mapped[str] = mapped_column(String(300))  # the route template the file came through
    filename: Mapped[str] = mapped_column(String(255))
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    stored_as: Mapped[str] = mapped_column(String(300))  # under <data_dir>/trial-files/<tenant>/
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ApiKey(Base):
    """A key a hospital system uses to call the machine endpoints (scoring, the claim check). Only an HMAC of the key is
    kept; the key itself is shown once, when it is made."""

    __tablename__ = "api_keys"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(100))
    prefix: Mapped[str] = mapped_column(String(16))  # the first characters, to recognise the key in a list
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    role: Mapped[str] = mapped_column(String(16), default="operator")
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    site_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # a branch: its network ranges apply to the key
    services: Mapped[list | None] = mapped_column(JSON, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    provider_id: Mapped[str | None] = mapped_column(String(100), nullable=True)


class Site(Base):
    """A hospital's branch (FHIR Location): where people work and, when the hospital turns network checks on, the
    address ranges its people and keys may come from (docs/SECURITY.md, "Network ranges")."""

    __tablename__ = "sites"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(120))
    city: Mapped[str] = mapped_column(String(120), default="")
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Riyadh")
    ip_ranges: Mapped[list] = mapped_column(JSON, default=list)  # CIDR strings, normalised ("10.1.0.0/16")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Invitation(Base):
    """A one-time link that lets a person join a hospital with the role, services and branches chosen for them; they
    set their own password. Only an HMAC of the link's token is kept (docs/SECURITY.md, "Invitations")."""

    __tablename__ = "invitations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    email: Mapped[str] = mapped_column(String(200))
    display_name: Mapped[str] = mapped_column(String(100), default="")
    role: Mapped[str] = mapped_column(String(16), default="operator")
    services: Mapped[list | None] = mapped_column(JSON, nullable=True)
    sites: Mapped[list | None] = mapped_column(JSON, nullable=True)
    service_roles: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # the role in each service it grants
    prefix: Mapped[str] = mapped_column(String(16))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    account_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuthGrant(Base):
    """What a browser holds between sign-ins (rcm.api.grants): `refresh` keeps a person signed in (a new short session
    without the password, up to `expires_at`, renewed on use), `device` lets a browser where the person passed the
    second step skip it for a while. Only an HMAC of the token is kept; `pwd` and `mfa` are fingerprints of the
    password hash and the authenticator secret when it was made, so a new password or a reset second step voids it."""

    __tablename__ = "auth_grants"
    __table_args__ = (Index("ix_auth_grants_account_kind", "account_id", "kind"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    account_id: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(16))  # refresh | device
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    # a refresh token is replaced on every use; the one before stays valid for a few seconds (two tabs at once)
    prev_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    console: Mapped[str] = mapped_column(String(8), default="app")
    method: Mapped[str] = mapped_column(String(16), default="password")  # how the person signed in: password | sso | ...
    pwd: Mapped[str] = mapped_column(String(16))
    mfa: Mapped[str | None] = mapped_column(String(16), nullable=True)
    user_agent: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SupportSession(Base):
    """Teriaq's owner acting in a hospital's admin console: only while the hospital allows it, for a stated reason, for
    a limited time; every change it makes is in the hospital's audit log (docs/SECURITY.md)."""

    __tablename__ = "support_sessions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    opened_by: Mapped[str] = mapped_column(String(100))
    reason: Mapped[str] = mapped_column(String(300))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_by: Mapped[str | None] = mapped_column(String(100), nullable=True)


class TrainingRun(Base):
    """A hospital's history file uploaded to train its own model, and what came of it. The file is kept encrypted until
    the training ends, then deleted; this row keeps counts and the comparison only, never patient rows."""

    __tablename__ = "training_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    uploaded_by: Mapped[str] = mapped_column(String(100))
    filename: Mapped[str] = mapped_column(String(255))
    file_key: Mapped[str | None] = mapped_column(String(255), nullable=True)  # where the encrypted file waits; None once gone
    rows: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="uploaded")  # uploaded | training | done | failed
    report: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SsoConnection(Base):
    """A hospital's own sign-in (rcm.admin.sso): its OpenID provider, the client Teriaq is registered as there (the
    secret sealed), the e-mail domains it vouches for (each domain belongs to one hospital), who may join through it,
    and whether its staff must use it."""

    __tablename__ = "sso_connections"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    provider: Mapped[str] = mapped_column(String(16))  # entra | google | oidc
    issuer: Mapped[str] = mapped_column(String(300))
    directory: Mapped[str | None] = mapped_column(String(64), nullable=True)  # Entra's tenant id (the token's tid)
    client_id: Mapped[str] = mapped_column(String(300))
    client_secret: Mapped[str] = mapped_column(Text)  # sealed (rcm.admin.sso.seal)
    domains: Mapped[list] = mapped_column(JSON, default=list)
    join: Mapped[str] = mapped_column(String(16), default="invited")  # invited | domain (anyone of the domains)
    default_role: Mapped[str] = mapped_column(String(16), default="viewer")
    enforce: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_by: Mapped[str] = mapped_column(String(100))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SsoLogin(Base):
    """One sign-in through a hospital's provider while it is under way (ten minutes, used once): the state's hash,
    the nonce and the PKCE verifier stay here, never in the browser's address."""

    __tablename__ = "sso_logins"
    state_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    nonce: Mapped[str] = mapped_column(String(100))
    verifier: Mapped[str] = mapped_column(String(100))
    console: Mapped[str] = mapped_column(String(8), default="app")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WorklistMark(Base):
    """A person's answer to one issue of the correction worklist: done, or not a problem (with a reason code, never free
    text, so no patient detail lands here)."""

    __tablename__ = "worklist_marks"
    __table_args__ = (UniqueConstraint("tenant_id", "batch_id", "issue_key", name="uq_worklist_mark"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    batch_id: Mapped[str] = mapped_column(String(36), index=True)
    issue_key: Mapped[str] = mapped_column(String(120))
    request_id: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    rule_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    user_id: Mapped[str] = mapped_column(String(100))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class MemberEvent(Base):
    """One service a member had on a date, for the cross-request rules (rcm.db.member_history).

    The member is an HMAC of the patient id (or of the pseudo key) with the deployment secret and the tenant, so it
    never leaves the tenant and cannot be turned back into the id; the request is an HMAC too. Nothing else is kept.
    """

    __tablename__ = "member_events"
    __table_args__ = (
        UniqueConstraint("tenant_id", "member_key", "service_key", "event_date", "request_hash", name="uq_member_event"),
        Index("ix_member_events_member", "tenant_id", "member_key"),
        Index("ix_member_events_date", "tenant_id", "event_date"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64))
    member_key: Mapped[str] = mapped_column(String(40))
    key_source: Mapped[str] = mapped_column(String(12))
    service_key: Mapped[str] = mapped_column(String(300))
    event_date: Mapped[date] = mapped_column(Date)
    request_hash: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


ALLOWED_COLUMNS = {
    "scored_lines": {
        "id", "batch_id", "tenant_id", "member_key", "request_hash", "line_hash", "light", "p_cut", "p_reject", "model_used",
        "clinical_quality", "rules_fired_ids", "model_version", "has_icd", "has_text", "has_age", "created_at",
    },
}
