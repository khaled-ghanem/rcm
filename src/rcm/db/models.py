"""Database tables. Only hashes, flags and probabilities are stored; never raw ids, text or names."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, UniqueConstraint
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


class ScoredLine(Base):
    __tablename__ = "scored_lines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str | None] = mapped_column(ForeignKey("batches.id"), nullable=True, index=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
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


ALLOWED_COLUMNS = {
    "scored_lines": {
        "id", "batch_id", "tenant_id", "request_hash", "line_hash", "light", "p_cut", "p_reject", "model_used",
        "clinical_quality", "rules_fired_ids", "model_version", "has_icd", "has_text", "has_age", "created_at",
    },
}
