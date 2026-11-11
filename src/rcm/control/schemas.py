"""Strict telemetry schemas deliberately reject arbitrary logs, SQL, patient records and extra payload fields."""

from __future__ import annotations

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, model_validator

from rcm.config.settings import ProductProfile
from rcm.platform.operations.report import Strict


class DeploymentIn(Strict):
    name: str = Field(min_length=1, max_length=100)
    environment: Literal["production", "staging", "demo"]
    product: ProductProfile
    region: str = Field(default="unverified", max_length=64)
    console_url: str | None = Field(default=None, max_length=300, pattern=r"^https://[^\s]+$")


class ContractIn(Strict):
    customer_id: UUID
    reference: str = Field(min_length=1, max_length=100)
    monthly_minor: int = Field(strict=True, ge=0, le=2_000_000_000)
    starts_on: date
    ends_on: date
    reseller: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def dates(self):
        if self.ends_on < self.starts_on:
            raise ValueError("contract end precedes start")
        return self


class InvoiceIn(Strict):
    customer_id: UUID
    number: str = Field(min_length=1, max_length=100)
    period: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    amount_minor: int = Field(strict=True, gt=0, le=2_000_000_000)
    due_on: date
    description: str = Field(min_length=1, max_length=300)


class PaymentIn(Strict):
    reference: str = Field(min_length=1, max_length=100)
    amount_minor: int = Field(strict=True, gt=0, le=2_000_000_000)
    kind: Literal["payment", "refund"] = "payment"
    paid_on: date

    @model_validator(mode="after")
    def real_date(self):
        if self.paid_on > date.today():
            raise ValueError("a payment must have actually occurred")
        return self


class CostIn(Strict):
    period: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    category: Literal["hosting", "ai", "support", "other"]
    amount_minor: int = Field(strict=True, gt=0, le=2_000_000_000)
    reference: str = Field(min_length=1, max_length=100)
    deployment_id: UUID | None = None


class ReasonIn(Strict):
    reason: str = Field(min_length=8, max_length=300)


# ---- entitlements issued by Control ---------------------------------------------------------------------------------
ServiceName = Literal["recovery", "insights", "prior_auth", "claims", "documentation"]
KeyService = Literal["prior_auth", "claims", "documentation"]
TENANT_ID = r"^[a-z0-9][a-z0-9_-]{1,62}[a-z0-9]$"


class OrganizationIn(Strict):
    tenant_id: str = Field(pattern=TENANT_ID)
    name: str = Field(min_length=1, max_length=200)
    kind: Literal["hospital", "medical_complex", "clinic", "lab", "radiology", "group", "other"] = "hospital"


class OrganizationUpdate(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    kind: Literal["hospital", "medical_complex", "clinic", "lab", "radiology", "group", "other"] | None = None
    status: Literal["active", "suspended"] | None = None
    reason: str = Field(min_length=8, max_length=300)


class SubscriptionTerms(Strict):
    plan: Literal["standard", "enterprise"] = "standard"
    status: Literal["trial", "active", "suspended", "cancelled"] = "active"
    starts_on: date
    ends_on: date
    grace_days: int = Field(default=14, ge=0, le=90)
    seats: int | None = Field(default=None, ge=0, le=100_000)
    sites_limit: int | None = Field(default=None, ge=1, le=1000)
    per_minute: int = Field(default=600, ge=1, le=100_000)
    monthly_limit: int | None = Field(default=None, ge=0, le=1_000_000_000)
    max_lines: int = Field(default=200, ge=1, le=500)
    provider_id: str | None = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def dates(self):
        if self.ends_on < self.starts_on:
            raise ValueError("subscription end precedes start")
        return self


class SubscriptionIn(SubscriptionTerms):
    organization_id: UUID
    service: ServiceName


class SubscriptionUpdate(SubscriptionTerms):
    reason: str = Field(min_length=8, max_length=300)


class DemoInviteIn(Strict):
    """A demo key for one prospect; `days` is how long it works (7 when omitted, at most 60)."""

    name: str = Field(min_length=1, max_length=100)
    organization: str = Field(default="", max_length=150)
    email: str = Field(default="", max_length=200)
    days: int | None = Field(default=None, ge=1, le=60)


class ApiKeyIn(Strict):
    organization_id: UUID
    service: KeyService
    name: str = Field(min_length=1, max_length=100)
    role: Literal["viewer", "operator"] = "operator"
    expires_at: AwareDatetime | None = None  # 90 days when omitted, at most 366
