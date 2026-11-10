"""Usage holds and completions stay in SQL so workers share one quota and retries cannot double-count."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import JSON, Boolean, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from rcm.db.models import Base


def now() -> datetime:
    return datetime.now(UTC)


class UsagePlan(Base):
    __tablename__ = "api_usage_plans"
    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    service: Mapped[str] = mapped_column(String(24), primary_key=True)
    monthly_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    per_minute: Mapped[int] = mapped_column(Integer, default=600)
    max_lines: Mapped[int] = mapped_column(Integer, default=200)
    provider_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_by: Mapped[str] = mapped_column(String(100))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class UsageBucket(Base):
    __tablename__ = "api_usage_buckets"
    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    service: Mapped[str] = mapped_column(String(24), primary_key=True)
    period: Mapped[str] = mapped_column(String(7), primary_key=True)
    used: Mapped[int] = mapped_column(Integer, default=0)
    reserved: Mapped[int] = mapped_column(Integer, default=0)
    completed_requests: Mapped[int] = mapped_column(Integer, default=0)
    # lines settled beyond the plan's monthly_limit (the owner's decision of 2026-11-10: billed, not refused, up to 105%)
    overage: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class UsageMinute(Base):
    __tablename__ = "api_usage_minutes"
    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    service: Mapped[str] = mapped_column(String(24), primary_key=True)
    minute: Mapped[str] = mapped_column(String(16), primary_key=True)
    requests: Mapped[int] = mapped_column(Integer, default=0)


class UsageOperation(Base):
    __tablename__ = "api_usage_operations"
    __table_args__ = (UniqueConstraint("tenant_id", "service", "idempotency_hash", name="uq_usage_idempotency"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), index=True)
    service: Mapped[str] = mapped_column(String(24), index=True)
    period: Mapped[str] = mapped_column(String(7), index=True)
    principal: Mapped[str] = mapped_column(String(100))
    key_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    site_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    idempotency_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    subject_hashes: Mapped[list] = mapped_column(JSON, default=list)
    state: Mapped[str] = mapped_column(String(16), default="running")
    units: Mapped[int] = mapped_column(Integer)
    model_version: Mapped[str | None] = mapped_column(String(100), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    response_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    response_redacted: Mapped[bool] = mapped_column(Boolean, default=False)
    response_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class UsageSubject(Base):
    __tablename__ = "api_usage_subjects"
    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    subject_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    operation_id: Mapped[str] = mapped_column(String(36), primary_key=True, index=True)
