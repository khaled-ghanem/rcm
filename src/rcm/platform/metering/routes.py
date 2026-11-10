"""Customers see their own usage; only the platform owner changes commercial limits and registered providers."""

from __future__ import annotations

from typing import Literal

from fastapi import Depends, FastAPI, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from rcm.db.models import AuditLog, Tenant
from rcm.platform.errors import ApiError
from rcm.platform.identity import User, require_owner, require_role
from rcm.platform.metering.models import UsagePlan
from rcm.platform.operations.entitlements import refuse_if_managed


class PlanIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    monthly_limit: int | None = Field(default=None, ge=0, le=2_000_000_000)
    per_minute: int = Field(default=600, ge=1, le=100_000)
    max_lines: int = Field(default=200, ge=1, le=5000)
    provider_id: str | None = Field(default=None, min_length=1, max_length=100)
    enabled: bool = True


def register_routes(app: FastAPI) -> None:
    @app.get("/v1/admin/api-usage")
    def my_usage(request: Request, period: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
                 user: User = Depends(require_role("admin"))):
        return request.app.state.meter.snapshot(user.tenant_id, period)

    @app.get("/v1/owner/tenants/{tenant_id}/api-usage")
    def usage(tenant_id: str, request: Request,
              period: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
              user: User = Depends(require_owner)):
        return request.app.state.meter.snapshot(tenant_id, period)

    @app.put("/v1/owner/tenants/{tenant_id}/api-plans/{service}")
    def save_plan(tenant_id: str, service: Literal["prior_auth", "claims"], body: PlanIn, request: Request,
                  user: User = Depends(require_owner)):
        refuse_if_managed(request.app.state.settings)
        with request.app.state.sessions.begin() as db:
            if db.get(Tenant, tenant_id) is None:
                raise ApiError(404, "not_found", "Organization not found")
            row = db.get(UsagePlan, (tenant_id, service))
            if row is None:
                row = UsagePlan(tenant_id=tenant_id, service=service, updated_by=user.user_id)
                db.add(row)
            for name, value in body.model_dump().items():
                setattr(row, name, value)
            row.updated_by = user.user_id
            db.add(AuditLog(tenant_id=tenant_id, user_id=user.user_id, action="api_plan_changed",
                            object_type="api_plan", object_id=service,
                            detail={"monthly_limit": body.monthly_limit, "per_minute": body.per_minute,
                                    "max_lines": body.max_lines, "enabled": body.enabled}))
        return request.app.state.meter.snapshot(tenant_id)
