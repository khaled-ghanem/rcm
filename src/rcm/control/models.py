"""Only deployment health, customer organizations and commercial records belong in this database."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from rcm.db.models import Base


def now() -> datetime:
    return datetime.now(UTC)


def identifier() -> str:
    return str(uuid.uuid4())


class Deployment(Base):
    __tablename__ = "control_deployments"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    name: Mapped[str] = mapped_column(String(100))
    environment: Mapped[str] = mapped_column(String(16))
    product: Mapped[str] = mapped_column(String(24))
    region: Mapped[str] = mapped_column(String(64), default="unverified")
    console_url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    key_prefix: Mapped[str] = mapped_column(String(16))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)


class Receipt(Base):
    __tablename__ = "control_receipts"
    __table_args__ = (UniqueConstraint("deployment_id", "event_id", name="uq_control_receipt"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    deployment_id: Mapped[str] = mapped_column(ForeignKey("control_deployments.id"), index=True)
    event_id: Mapped[str] = mapped_column(String(36))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Customer(Base):
    __tablename__ = "control_customers"
    __table_args__ = (UniqueConstraint("deployment_id", "tenant_id", name="uq_control_customer"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    deployment_id: Mapped[str] = mapped_column(ForeignKey("control_deployments.id"), index=True)
    tenant_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(24), default="other")
    members: Mapped[int] = mapped_column(Integer, default=0)
    subscriptions: Mapped[list] = mapped_column(JSON, default=list)
    usage: Mapped[dict] = mapped_column(JSON, default=dict)
    privacy: Mapped[dict] = mapped_column(JSON, default=dict)
    activation: Mapped[list] = mapped_column(JSON, default=list)
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class CustomerUsage(Base):
    __tablename__ = "control_customer_usage"
    customer_id: Mapped[str] = mapped_column(ForeignKey("control_customers.id"), primary_key=True)
    period: Mapped[str] = mapped_column(String(7), primary_key=True)
    service: Mapped[str] = mapped_column(String(24), primary_key=True)
    used: Mapped[int] = mapped_column(Integer)
    reserved: Mapped[int] = mapped_column(Integer)
    completed_requests: Mapped[int] = mapped_column(Integer)
    monthly_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Contract(Base):
    __tablename__ = "control_contracts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    customer_id: Mapped[str] = mapped_column(ForeignKey("control_customers.id"), index=True)
    reference: Mapped[str] = mapped_column(String(100), unique=True)
    monthly_minor: Mapped[int] = mapped_column(Integer)
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), default="active")
    reseller: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Invoice(Base):
    __tablename__ = "control_invoices"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    customer_id: Mapped[str] = mapped_column(ForeignKey("control_customers.id"), index=True)
    number: Mapped[str] = mapped_column(String(100), unique=True)
    period: Mapped[str] = mapped_column(String(7), index=True)
    amount_minor: Mapped[int] = mapped_column(Integer)
    collected_minor: Mapped[int] = mapped_column(Integer, default=0)
    due_on: Mapped[date] = mapped_column(Date)
    state: Mapped[str] = mapped_column(String(16), default="issued")
    description: Mapped[str] = mapped_column(String(300))
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Payment(Base):
    __tablename__ = "control_payments"
    __table_args__ = (UniqueConstraint("invoice_id", "reference", name="uq_control_payment_reference"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("control_invoices.id"), index=True)
    reference: Mapped[str] = mapped_column(String(100))
    amount_minor: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(16))
    recorded_by: Mapped[str] = mapped_column(String(100))
    paid_on: Mapped[date] = mapped_column(Date, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Cost(Base):
    __tablename__ = "control_costs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    period: Mapped[str] = mapped_column(String(7), index=True)
    category: Mapped[str] = mapped_column(String(24))
    amount_minor: Mapped[int] = mapped_column(Integer)
    reference: Mapped[str] = mapped_column(String(100), unique=True)
    deployment_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    recorded_by: Mapped[str] = mapped_column(String(100))
    state: Mapped[str] = mapped_column(String(16), default="recorded")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Alert(Base):
    __tablename__ = "control_alerts"
    fingerprint: Mapped[str] = mapped_column(String(160), primary_key=True)
    deployment_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    code: Mapped[str] = mapped_column(String(64))
    severity: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(16), default="open")
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acknowledged_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)


class Notification(Base):
    __tablename__ = "control_notifications"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    fingerprint: Mapped[str] = mapped_column(String(160), index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    state: Mapped[str] = mapped_column(String(16), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_attempt: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(40), nullable=True)


class OperatorAudit(Base):
    __tablename__ = "control_audit"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(100))
    action: Mapped[str] = mapped_column(String(64))
    object_id: Mapped[str] = mapped_column(String(100))
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


# ---- entitlements: Control is the source of organizations, service subscriptions and API keys ----------------------
# Each product deployment pulls a signed snapshot of its own service (rcm.control.entitlements) and enforces it locally.


class Organization(Base):
    __tablename__ = "control_organizations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    tenant_id: Mapped[str] = mapped_column(String(64), unique=True)  # the id the deployments use
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(24), default="hospital")
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | suspended
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class ServiceSubscription(Base):
    __tablename__ = "control_subscriptions"
    __table_args__ = (UniqueConstraint("organization_id", "service", name="uq_control_subscription"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    organization_id: Mapped[str] = mapped_column(ForeignKey("control_organizations.id"), index=True)
    service: Mapped[str] = mapped_column(String(24))
    plan: Mapped[str] = mapped_column(String(16), default="standard")  # standard | enterprise
    status: Mapped[str] = mapped_column(String(16), default="active")  # trial | active | suspended | cancelled
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date] = mapped_column(Date)
    grace_days: Mapped[int] = mapped_column(Integer, default=14)
    seats: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sites_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)  # branches it covers; None = all
    per_minute: Mapped[int] = mapped_column(Integer, default=600)
    monthly_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_lines: Mapped[int] = mapped_column(Integer, default=200)
    provider_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class ControlApiKey(Base):
    """A hospital system's key for one service. Only its SHA-256 is kept; the key is shown once."""

    __tablename__ = "control_api_keys"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    organization_id: Mapped[str] = mapped_column(ForeignKey("control_organizations.id"), index=True)
    service: Mapped[str] = mapped_column(String(24))
    name: Mapped[str] = mapped_column(String(100))
    prefix: Mapped[str] = mapped_column(String(16))
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    role: Mapped[str] = mapped_column(String(16), default="operator")  # viewer | operator
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    provider_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ControlDemoInvite(Base):
    """A demo key the owner gives a prospect after the introductory meeting. Only its SHA-256 is kept; the key is shown
    once. The demo deployment pulls these signed (rcm.control.pull) and checks a key by the same SHA-256, so the two
    share no secret. The name, organization and e-mail are the prospect's business contact, never patient data."""

    __tablename__ = "control_demo_invites"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    name: Mapped[str] = mapped_column(String(100))
    organization: Mapped[str] = mapped_column(String(150), default="")
    email: Mapped[str] = mapped_column(String(200), default="")
    prefix: Mapped[str] = mapped_column(String(16))
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class EntitlementPull(Base):
    """When each deployment last fetched its snapshot (an alert fires when one stops pulling)."""

    __tablename__ = "control_entitlement_pulls"
    deployment_id: Mapped[str] = mapped_column(ForeignKey("control_deployments.id"), primary_key=True)
    pulled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, default=0)


class ServerAction(Base):
    """One allow-listed action on a deployment of the main server, sent through AWS Systems Manager
    (rcm.control.server). `running` holds the deployment while the action runs and is cleared when it ends: the
    unique constraint lets one action run per deployment at a time (NULLs do not collide)."""

    __tablename__ = "control_server_actions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    deployment: Mapped[str] = mapped_column(String(32), index=True)
    action: Mapped[str] = mapped_column(String(16))
    tag: Mapped[str] = mapped_column(String(32), default="")
    command_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="sending")
    running: Mapped[str | None] = mapped_column(String(32), nullable=True, unique=True)
    output: Mapped[str] = mapped_column(Text, default="")  # the first 2,000 characters, secrets masked
    requested_by: Mapped[str] = mapped_column(String(100))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Enrollment(Base):
    """A one-time code with which a newly provisioned service fetches its agent key (rcm.control.deploys): random,
    kept only as an HMAC, single use, valid 15 minutes. It travels to the server in an SSM parameter; the key comes
    back to the server over HTTPS and never passes through AWS."""

    __tablename__ = "control_enrollments"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    deployment_id: Mapped[str] = mapped_column(ForeignKey("control_deployments.id"), index=True)
    service: Mapped[str] = mapped_column(String(24))
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ServiceState(Base):
    """Where each of the five services stands on the main server: not_deployed, deploying, running, retiring,
    retired or failed, the step it is at (provision, routes, deploy, retire) and the release it was deployed with."""

    __tablename__ = "control_services"
    service: Mapped[str] = mapped_column(String(24), primary_key=True)
    state: Mapped[str] = mapped_column(String(16), default="not_deployed")
    step: Mapped[str] = mapped_column(String(16), default="")
    tag: Mapped[str] = mapped_column(String(32), default="")
    deployment_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    error: Mapped[str] = mapped_column(String(80), default="")
    updated_by: Mapped[str] = mapped_column(String(100), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class BackupListing(Base):
    """A deployment's backup copies on the main server as its last `backups` action listed them: names, sizes and
    times only (rcm.control.data)."""

    __tablename__ = "control_backup_listings"
    deployment: Mapped[str] = mapped_column(String(32), primary_key=True)
    files: Mapped[list] = mapped_column(JSON, default=list)
    listed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class RestoreDrill(Base):
    """One restore drill: the newest copy restored into a throwaway container, its integrity and row counts against
    the live database's. Counts and table names only, never a row."""

    __tablename__ = "control_restore_drills"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    deployment: Mapped[str] = mapped_column(String(32), index=True)
    action_id: Mapped[str] = mapped_column(String(36))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    backup: Mapped[str] = mapped_column(String(100), default="")
    ok: Mapped[bool] = mapped_column(Boolean, default=False)
    seconds: Mapped[int] = mapped_column(Integer, default=0)
    integrity: Mapped[str] = mapped_column(String(40), default="")
    tables: Mapped[dict] = mapped_column(JSON, default=dict)  # table -> [rows in the copy, rows live]
    missing: Mapped[list] = mapped_column(JSON, default=list)
    requested_by: Mapped[str] = mapped_column(String(100), default="")


class PurgeReceipt(Base):
    """One organization purged from one deployment: who, when, why, and what went, as counts. Never a row's content.
    The backups listed still hold the organization until they age out; nothing edits them (rcm.control.data)."""

    __tablename__ = "control_purge_receipts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    deployment: Mapped[str] = mapped_column(String(32), index=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    organization_id: Mapped[str] = mapped_column(String(36))
    organization_name: Mapped[str] = mapped_column(String(200))
    reason: Mapped[str] = mapped_column(String(300))
    action_id: Mapped[str] = mapped_column(String(36), unique=True)
    status: Mapped[str] = mapped_column(String(16), default="running")  # running | done | failed
    tables: Mapped[dict] = mapped_column(JSON, default=dict)  # table -> rows deleted
    rows: Mapped[int] = mapped_column(Integer, default=0)
    files: Mapped[dict] = mapped_column(JSON, default=dict)  # found, removed, failed
    backups: Mapped[list] = mapped_column(JSON, default=list)  # encrypted backups: name, made, ages_out
    host_backups: Mapped[list] = mapped_column(JSON, default=list)  # copies on the server: name, time
    requested_by: Mapped[str] = mapped_column(String(100))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
