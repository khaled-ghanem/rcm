"""The heartbeat a deployment sends Control (POST /v1/control/ingest): strict schemas that refuse logs, SQL, patient
records and any extra field. In the kernel, because every deployment builds the report; Control validates it.
"""

from __future__ import annotations

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class HostReport(Strict):
    cpu_percent: float | None = Field(default=None, ge=0, le=100)
    memory_percent: float | None = Field(default=None, ge=0, le=100)
    disk_percent: float = Field(ge=0, le=100)
    disk_free_bytes: int = Field(ge=0)


class DatabaseReport(Strict):
    reachable: bool
    size_bytes: int = Field(ge=0)
    claims: int = Field(default=0, ge=0)
    packages: int = Field(default=0, ge=0)
    users: int = Field(default=0, ge=0)


class BackupReport(Strict):
    state: Literal["never", "running", "completed", "failed"] = "never"
    last_success: AwareDatetime | None = None
    last_restore_verified: AwareDatetime | None = None
    replica_copies: int = Field(default=0, ge=0, le=100)
    size_bytes: int = Field(default=0, ge=0)


class UsageRow(Strict):
    period: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    service: Literal["prior_auth", "claims", "documentation"]  # the metered services
    used: int = Field(ge=0)
    reserved: int = Field(ge=0)
    completed_requests: int = Field(ge=0)
    monthly_limit: int | None = Field(default=None, ge=0)
    overage: int = Field(default=0, ge=0)  # lines settled beyond monthly_limit (billed; refused only past 105%)


class SubscriptionRow(Strict):
    service: Literal["prior_auth", "claims", "recovery", "documentation", "insights"]
    state: Literal["active", "trial", "grace", "scheduled", "expired", "suspended"]
    ends_on: date | None = None
    seats: int | None = Field(default=None, ge=0)


class PrivacyCounts(Strict):
    open: int = Field(default=0, ge=0)
    overdue: int = Field(default=0, ge=0)
    completed: int = Field(default=0, ge=0)


class ActivationRow(Strict):
    service: Literal["prior_auth", "claims", "recovery"]
    event: Literal["first_assessed_line", "first_checked_claim", "first_approved_reply"]
    occurred_at: AwareDatetime


class CustomerReport(Strict):
    tenant_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    kind: str = Field(max_length=24)
    members: int = Field(ge=0)
    subscriptions: list[SubscriptionRow] = Field(default_factory=list, max_length=5)
    usage: list[UsageRow] = Field(default_factory=list, max_length=6)
    privacy: PrivacyCounts = Field(default_factory=PrivacyCounts)
    activation: list[ActivationRow] = Field(default_factory=list, max_length=3)


class Heartbeat(Strict):
    event_id: UUID
    observed_at: AwareDatetime
    api_ready: bool
    release: str = Field(max_length=64)
    period: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    host: HostReport
    database: DatabaseReport
    backup: BackupReport
    requests: int = Field(default=0, ge=0)
    errors: int = Field(default=0, ge=0)
    max_latency_ms: int = Field(default=0, ge=0)
    stale_reservations: int = Field(default=0, ge=0)
    customers: list[CustomerReport] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def coherent(self):
        if self.errors > self.requests:
            raise ValueError("errors cannot exceed requests")
        if len({c.tenant_id for c in self.customers}) != len(self.customers):
            raise ValueError("duplicate organization in report")
        return self
