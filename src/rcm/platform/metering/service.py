"""Reserve quota before computation and settle only successful checks, with encrypted retry results.

SQL uniqueness handles duplicate requests and conditional updates protect limits across processes. A retry keeps the
original accounting month and result. Patient inputs are represented only by keyed hashes; responses expire after
24 hours and are encrypted using this deployment's configured data key. Counts are usage, not collected money.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from cryptography.fernet import Fernet, MultiFernet
from fastapi.encoders import jsonable_encoder
from sqlalchemy import case, select, update
from sqlalchemy.exc import IntegrityError

from rcm.config.settings import API_PROFILES, secret_value
from rcm.db.models import ApiKey
from rcm.jsonutil import json_safe
from rcm.platform.errors import ApiError
from rcm.platform.metering.models import UsageBucket, UsageMinute, UsageOperation, UsagePlan, UsageSubject
from rcm.platform.operations.metrics import activate
from rcm.platform.sql import insert_for

ORGANIZATION_PER_MINUTE = 600  # an organization's requests a minute per service when no plan says otherwise
# Monthly volume (decision 2026-11-10): per-minute limits stay hard; past 100% of monthly_limit a request still
# succeeds and its lines beyond the plan are recorded as overage (Control alerts); only past 105% is it refused.
HARD_CAP_PERCENT = 105


def key_bucket(key_id: int) -> str:
    """The per-key minute count shares the organization's table: its `service` column names the key instead."""
    return f"key:{key_id}"


def limit_key(sessions, settings, tenant: str, key_id: int, at: datetime | None = None) -> None:
    """Count one call of a hospital-system key in its minute; 429 `api_key_rate_limit` past RCM_API_KEY_PER_MINUTE.

    Every key-callable route passes here (rcm.platform.identity.current_user), metered or not, on every worker alike."""
    minute = (at or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M")
    bucket = key_bucket(key_id)
    with sessions.begin() as db:
        db.execute(insert_for(db, UsageMinute).values(tenant_id=tenant, service=bucket, minute=minute,
                   requests=0).on_conflict_do_nothing())
        changed = db.execute(update(UsageMinute).where(UsageMinute.tenant_id == tenant, UsageMinute.service == bucket,
                               UsageMinute.minute == minute,
                               UsageMinute.requests < settings.api_key_per_minute).values(
                                   requests=UsageMinute.requests + 1))
        if changed.rowcount != 1:
            raise ApiError(429, "api_key_rate_limit", "This API key has reached its requests-per-minute limit")


def utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def digest(secret: str, tenant: str, purpose: str, value: str) -> str:
    return hmac.new(f"{secret}:{tenant}:{purpose}".encode(), value.encode(), hashlib.sha256).hexdigest()


def data_cipher(keys: str) -> MultiFernet | None:
    parts = [k.strip() for k in keys.split(",") if k.strip()]
    return MultiFernet([Fernet(k.encode()) for k in parts]) if parts else None


@dataclass(frozen=True)
class Hold:
    operation_id: str | None
    replay: dict | None = None


class Meter:
    def __init__(self, sessions, settings):
        self.sessions, self.settings = sessions, settings

    def begin(self, tenant: str, service: str, principal: str, payload: dict, units: int,
              idempotency_key: str | None, *, site_id: int | None = None,
              key_id: int | None = None, subjects: list[str] | None = None, at: datetime | None = None) -> Hold:
        if not self.settings.metering_enabled or tenant == self.settings.demo_tenant:
            return Hold(None)
        at = at or datetime.now(UTC)
        subjects = sorted({s.strip() for s in subjects or [] if s and s.strip()})
        if idempotency_key is not None and (not 1 <= len(idempotency_key) <= 200
                                           or not idempotency_key.isascii() or any(c.isspace() for c in idempotency_key)):
            raise ApiError(422, "idempotency_key", "Use an ASCII Idempotency-Key of at most 200 characters without spaces")
        if idempotency_key and data_cipher(secret_value(self.settings.data_key)) is None:
            raise ApiError(503, "idempotency_encryption", "Encrypted retry storage is not configured")
        if idempotency_key and not subjects and self.settings.env == "prod" and self.settings.product_profile in API_PROFILES:
            raise ApiError(422, "idempotency_subject", "A stable patient identifier is required to cache a clinical retry response")
        fingerprint = digest(secret_value(self.settings.hash_secret), tenant, service,
                             json.dumps(jsonable_encoder(json_safe(payload)), sort_keys=True, separators=(",", ":"), ensure_ascii=False))
        idem = digest(secret_value(self.settings.hash_secret), tenant, "idempotency", idempotency_key) if idempotency_key else None
        op_id = str(uuid.uuid4())
        try:
            with self.sessions.begin() as db:
                # The unique insertion happens first: duplicate calls never reserve additional quota.
                db.add(UsageOperation(id=op_id, tenant_id=tenant, service=service, period=at.strftime("%Y-%m"),
                                     principal=principal, key_id=key_id, site_id=site_id, idempotency_hash=idem,
                                     fingerprint=fingerprint, state="running", units=units, started_at=at,
                                     subject_hashes=[digest(secret_value(self.settings.hash_secret), tenant, "subject", s)
                                                     for s in sorted(set(subjects or []))]))
                db.flush()
                for subject in sorted(set(subjects or [])):
                    db.add(UsageSubject(tenant_id=tenant,
                           subject_hash=digest(secret_value(self.settings.hash_secret), tenant, "subject", subject), operation_id=op_id))
                self._reserve(db, tenant, service, units, at, key_id)
        except IntegrityError:
            if idem is None:
                raise
            with self.sessions() as db:
                old = db.scalar(select(UsageOperation).where(UsageOperation.tenant_id == tenant,
                                                           UsageOperation.service == service,
                                                           UsageOperation.idempotency_hash == idem))
                if old is None:
                    raise
                if not hmac.compare_digest(old.fingerprint, fingerprint):
                    raise ApiError(409, "idempotency_conflict", "This Idempotency-Key was used for different inputs") from None
                if old.site_id != site_id:
                    raise ApiError(403, "idempotency_scope", "The original request belongs to another branch") from None
                self._check_plan(db, tenant, service, key_id)
                if old.state == "completed":
                    if old.response_ciphertext and old.response_expires_at and utc(old.response_expires_at) > at:
                        cipher = data_cipher(secret_value(self.settings.data_key))
                        if cipher is None:
                            raise ApiError(503, "idempotency_encryption", "Encrypted retry storage is unavailable") from None
                        return Hold(old.id, json.loads(cipher.decrypt(old.response_ciphertext.encode())))
                    raise ApiError(409, "idempotency_expired", "The retry result has expired; no extra usage was recorded") from None
                if old.state != "failed":
                    raise ApiError(409, "idempotency_in_progress", "The original request is still processing") from None
                old_id = old.id
            # A failed request may be retried with its key. Compare-and-set permits only one retry worker.
            with self.sessions.begin() as db:
                changed = db.execute(update(UsageOperation).where(UsageOperation.id == old_id,
                                                                 UsageOperation.state == "failed").values(
                    state="running", period=at.strftime("%Y-%m"), started_at=at, finished_at=None))
                if changed.rowcount != 1:
                    raise ApiError(409, "idempotency_in_progress", "The original request is still processing") from None
                self._reserve(db, tenant, service, units, at, key_id)
            op_id = old_id
        return Hold(op_id)

    def _check_plan(self, db, tenant: str, service: str, key_id: int | None):
        plan = db.get(UsagePlan, (tenant, service))
        if plan is None and self.settings.env == "prod" and self.settings.product_profile in API_PROFILES:
            raise ApiError(403, "api_plan_required", "The platform operator must register an API plan, including any unlimited allowance")
        if plan is not None and not plan.enabled:
            raise ApiError(403, "api_license_suspended", "API use is disabled for this organization and service")
        if plan and plan.provider_id and key_id is not None:
            key = db.get(ApiKey, key_id)
            if key is None or key.tenant_id != tenant or key.provider_id != plan.provider_id:
                raise ApiError(403, "api_provider", "The key does not match the registered provider")
        return plan

    def _reserve(self, db, tenant: str, service: str, units: int, at: datetime, key_id: int | None) -> None:
        plan = self._check_plan(db, tenant, service, key_id)
        maximum = plan.max_lines if plan else self.settings.api_max_lines
        if units < 1 or units > maximum:
            raise ApiError(422, "api_line_limit", "The request exceeds the licensed number of service lines",
                           [{"maximum": maximum}])
        period = at.strftime("%Y-%m")
        db.execute(insert_for(db, UsageBucket).values(tenant_id=tenant, service=service, period=period,
                   used=0, reserved=0, completed_requests=0).on_conflict_do_nothing())
        query = update(UsageBucket).where(UsageBucket.tenant_id == tenant, UsageBucket.service == service,
                                         UsageBucket.period == period)
        if plan is not None and plan.monthly_limit is not None:  # the hard stop is 105% of the plan, checked atomically
            query = query.where((UsageBucket.used + UsageBucket.reserved + units) * 100
                                <= plan.monthly_limit * HARD_CAP_PERCENT)
        changed = db.execute(query.values(reserved=UsageBucket.reserved + units))
        if changed.rowcount != 1:
            raise ApiError(429, "api_monthly_quota", "The monthly service-line quota is exhausted",
                           [{"period": period, "limit": plan.monthly_limit if plan else None,
                             "hard_cap_percent": HARD_CAP_PERCENT}])
        minute = at.strftime("%Y-%m-%dT%H:%M")
        db.execute(insert_for(db, UsageMinute).values(tenant_id=tenant, service=service, minute=minute,
                   requests=0).on_conflict_do_nothing())
        rate = plan.per_minute if plan else ORGANIZATION_PER_MINUTE
        changed = db.execute(update(UsageMinute).where(UsageMinute.tenant_id == tenant, UsageMinute.service == service,
                               UsageMinute.minute == minute, UsageMinute.requests < rate).values(
                                   requests=UsageMinute.requests + 1))
        if changed.rowcount != 1:
            raise ApiError(429, "api_rate_limit", "The organization has reached its requests-per-minute limit")

    def complete(self, hold: Hold, response: dict[str, Any], model_version: str | None = None) -> None:
        if hold.operation_id is None or hold.replay is not None:
            return
        at = datetime.now(UTC)
        with self.sessions.begin() as db:
            row = db.get(UsageOperation, hold.operation_id)
            if row is None or row.state != "running":
                raise ApiError(409, "usage_state", "The usage reservation is no longer running")
            cipher = data_cipher(secret_value(self.settings.data_key)) if row.idempotency_hash and not row.response_redacted else None
            encrypted = cipher.encrypt(json.dumps(jsonable_encoder(json_safe(response)), separators=(",", ":")).encode()).decode() if cipher else None
            changed = db.execute(update(UsageOperation).where(UsageOperation.id == row.id,
                                   UsageOperation.state == "running").values(state="completed", finished_at=at,
                                   model_version=model_version,
                                   response_ciphertext=case((UsageOperation.response_redacted.is_(True), None), else_=encrypted),
                                   response_expires_at=case((UsageOperation.response_redacted.is_(True), None),
                                       else_=at + timedelta(hours=24) if encrypted else None)))
            if changed.rowcount != 1:
                raise ApiError(409, "usage_state", "Another worker settled this reservation")
            plan = db.get(UsagePlan, (row.tenant_id, row.service))
            limit = plan.monthly_limit if plan is not None else None
            used = UsageBucket.used + row.units
            overage = case((used > limit, used - limit), else_=0) if limit is not None else UsageBucket.overage
            db.execute(update(UsageBucket).where(UsageBucket.tenant_id == row.tenant_id,
                       UsageBucket.service == row.service, UsageBucket.period == row.period).values(
                           reserved=UsageBucket.reserved - row.units, used=used,
                           completed_requests=UsageBucket.completed_requests + 1, overage=overage))
            if row.service == "prior_auth" and any(ln.get("p_cut") is not None for ln in response.get("lines", [])):
                activate(db, row.tenant_id, row.service, "first_assessed_line")
            elif row.service == "claims" and response.get("items"):
                activate(db, row.tenant_id, row.service, "first_checked_claim")

    def fail(self, hold: Hold) -> None:
        if hold.operation_id is None or hold.replay is not None:
            return
        with self.sessions.begin() as db:
            row = db.get(UsageOperation, hold.operation_id)
            if row is None or row.state != "running":
                return
            changed = db.execute(update(UsageOperation).where(UsageOperation.id == row.id,
                               UsageOperation.state == "running").values(state="failed", finished_at=datetime.now(UTC)))
            if changed.rowcount == 1:
                db.execute(update(UsageBucket).where(UsageBucket.tenant_id == row.tenant_id,
                           UsageBucket.service == row.service, UsageBucket.period == row.period).values(
                               reserved=UsageBucket.reserved - row.units))

    def snapshot(self, tenant: str, period: str | None = None) -> dict:
        period = period or datetime.now(UTC).strftime("%Y-%m")
        with self.sessions() as db:
            plans = db.scalars(select(UsagePlan).where(UsagePlan.tenant_id == tenant)).all()
            rows = db.scalars(select(UsageBucket).where(UsageBucket.tenant_id == tenant, UsageBucket.period == period)).all()
            usage, planmap = {r.service: r for r in rows}, {p.service: p for p in plans}
            return {"tenant_id": tenant, "period": period, "unit": "completed_service_line_check",
                    "plans": [{"service": p.service, "monthly_limit": p.monthly_limit, "per_minute": p.per_minute,
                               "max_lines": p.max_lines, "provider_id": p.provider_id, "enabled": p.enabled} for p in plans],
                    "services": [{"service": service, "used": usage[service].used if service in usage else 0,
                                  "reserved": usage[service].reserved if service in usage else 0,
                                  "overage": usage[service].overage if service in usage else 0,
                                  "completed_requests": usage[service].completed_requests if service in usage else 0,
                                  "monthly_limit": planmap[service].monthly_limit if service in planmap else None}
                                 for service in sorted(set(usage) | set(planmap))]}
