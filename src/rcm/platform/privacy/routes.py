"""Hospital administrators handle verified requests even after subscription expiry; support/API keys cannot erase data."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime
from typing import Literal
from uuid import UUID

from fastapi import Depends, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select, update
from starlette.concurrency import run_in_threadpool

from rcm.db.models import Tenant
from rcm.jsonutil import json_safe
from rcm.platform.errors import ApiError
from rcm.platform.identity import User
from rcm.platform.privacy.models import DataPolicy, PrivacyRequest
from rcm.platform.privacy.service import PrivacyService, event, policy_json
from rcm.platform.workspaces.routes import Confirmation, admin, reauthenticate


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PolicyIn(Strict):
    agreement_reference: str = Field(min_length=3, max_length=120)
    purpose: str = Field(min_length=10, max_length=300)
    lawful_basis: Literal["legal_obligation", "contractual_necessity", "explicit_consent", "other_authorized_basis"]
    retention_days: int = Field(ge=1, le=36500)
    preserve_until: date | None = None
    legal_hold: bool = False
    training_allowed: bool = False
    training_reference: str | None = Field(default=None, max_length=120)
    four_eyes: bool = True
    accepted: Literal[True]
    expected_version: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def training_authority(self):
        if self.training_allowed and not self.training_reference:
            raise ValueError("Training requires a separate documented authorization")
        return self


class CreateIn(Strict):
    kind: Literal["export", "delete"]
    patient_id: str = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=3, max_length=300)


class VerifyIn(Strict):
    identity_verified: Literal[True]
    method: Literal["in_person", "authorized_hospital_record"]
    evidence_reference: str = Field(min_length=3, max_length=200)


class ExternalIn(Confirmation):
    evidence_reference: str = Field(min_length=3, max_length=300)
    backups_and_processors_verified: Literal[True]


class DeliveryIn(Strict):
    delivered_to_verified_subject: Literal[True]
    evidence_reference: str = Field(min_length=3, max_length=300)


def register_routes(app: FastAPI) -> None:
    def service(request: Request) -> PrivacyService:
        return request.app.state.privacy

    @app.get("/v1/privacy/policy")
    def get_policy(request: Request, user: User = Depends(admin)):
        with request.app.state.sessions() as db:
            return {"policy": policy_json(db.get(DataPolicy, user.tenant_id))}

    @app.put("/v1/privacy/policy")
    def set_policy(body: PolicyIn, request: Request, user: User = Depends(admin)):
        values = body.model_dump(exclude={"accepted", "expected_version"})
        version = hashlib.sha256(json.dumps(jsonable_encoder(json_safe(values)), sort_keys=True).encode()).hexdigest()
        with request.app.state.sessions.begin() as db:
            db.execute(update(Tenant).where(Tenant.id == user.tenant_id).values(name=Tenant.name))
            policy = db.get(DataPolicy, user.tenant_id)
            if policy is not None and body.expected_version != policy.version:
                raise ApiError(409, "privacy_policy_conflict", "Reload the policy before saving changes")
            if policy is None:
                policy = DataPolicy(tenant_id=user.tenant_id, version=version, accepted_by=user.user_id, **values)
                db.add(policy)
            else:
                for name, value in values.items():
                    setattr(policy, name, value)
                policy.version, policy.accepted_by, policy.accepted_at = version, user.user_id, datetime.now(UTC)
            event(db, user.tenant_id, user.user_id, "privacy_policy_accepted", user.tenant_id)
            db.flush()
            return {"policy": policy_json(policy)}

    @app.get("/v1/privacy/requests")
    def requests(request: Request, user: User = Depends(admin)):
        with request.app.state.sessions() as db:
            rows = db.scalars(select(PrivacyRequest).where(PrivacyRequest.tenant_id == user.tenant_id).order_by(
                PrivacyRequest.created_at.desc()).limit(200)).all()
            return {"requests": [service(request).public(row) for row in rows]}

    @app.post("/v1/privacy/requests", status_code=201)
    def create(body: CreateIn, request: Request, user: User = Depends(admin)):
        return service(request).create(user.tenant_id, user.user_id, body.kind, body.patient_id, body.reason)

    @app.post("/v1/privacy/requests/{request_id}/verify")
    def verify(request_id: UUID, body: VerifyIn, request: Request, user: User = Depends(admin)):
        return service(request).verify(user.tenant_id, user.user_id, str(request_id), body.method, body.evidence_reference)

    @app.post("/v1/privacy/requests/{request_id}/approve")
    def approve(request_id: UUID, request: Request, user: User = Depends(admin)):
        return service(request).approve(user.tenant_id, user.user_id, str(request_id))

    @app.post("/v1/privacy/requests/{request_id}/execute")
    async def execute(request_id: UUID, body: Confirmation, request: Request, user: User = Depends(admin)):
        with request.app.state.sessions.begin() as db:
            reauthenticate(db, request, user, body)
        return await run_in_threadpool(service(request).fulfil, user.tenant_id, user.user_id, str(request_id))

    @app.get("/v1/privacy/requests/{request_id}/export")
    async def download(request_id: UUID, request: Request, user: User = Depends(admin)):
        content = await run_in_threadpool(service(request).download, user.tenant_id, user.user_id, str(request_id))
        return Response(content, media_type="application/zip", headers={
            "Content-Disposition": f'attachment; filename="privacy-export-{request_id}.zip"', "Cache-Control": "no-store"})

    @app.post("/v1/privacy/requests/{request_id}/complete-erasure")
    def complete(request_id: UUID, body: ExternalIn, request: Request, user: User = Depends(admin)):
        with request.app.state.sessions.begin() as db:
            reauthenticate(db, request, user, body)
        return service(request).acknowledge_external_erasure(user.tenant_id, user.user_id, str(request_id), body.evidence_reference)

    @app.post("/v1/privacy/requests/{request_id}/complete-export")
    def delivered(request_id: UUID, body: DeliveryIn, request: Request, user: User = Depends(admin)):
        return service(request).record_export_delivery(user.tenant_id, user.user_id, str(request_id), body.evidence_reference)
