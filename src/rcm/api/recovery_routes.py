"""Recovery workflow routes: the work queue of denied claims, the agent's packages, human review and payer answers.

Reading needs viewer; preparing, reviewing and recording answers need operator (the claims team). Nothing is sent to a
payer from here: "sent" records that a person sent the approved package.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any, Literal

from fastapi import BackgroundTasks, Depends, FastAPI, Request
from pydantic import BaseModel, ConfigDict, Field

from rcm.admin import branches
from rcm.api.plan_routes import four_eyes_on
from rcm.api.security import ApiError, User, require_role
from rcm.jsonutil import json_safe
from rcm.recovery_agent.service import FourEyes, NotFound, RecoveryError, RecoveryService


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str | None = Field(default=None, max_length=1000)
    letter_en: str | None = Field(default=None, max_length=50_000)
    letter_ar: str | None = Field(default=None, max_length=50_000)
    sent_on: date | None = None


class AnswerItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_seq: int = Field(ge=1)
    outcome: Literal["approved", "partial", "denied"]
    approved_amount: float = Field(default=0.0, ge=0)
    approved_qty: float | None = Field(default=None, ge=0)
    reason_codes: list[str] = Field(default_factory=list, max_length=10)
    remark: str | None = Field(default=None, max_length=2000)
    info_request: str | None = Field(default=None, max_length=2000)


class AnswerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decided_on: date
    items: list[AnswerItemIn] = Field(min_length=1, max_length=500)


def register_recovery_routes(app: FastAPI) -> None:
    def service(request: Request) -> RecoveryService:
        return request.app.state.recovery

    def guarded(call: Callable[[], Any]) -> Any:
        try:
            return json_safe(call())
        except NotFound as exc:
            raise ApiError(404, "not_found", "Claim or package not found") from exc
        except FourEyes as exc:  # its own code: the app words it
            raise ApiError(409, "four_eyes", str(exc)) from exc
        except RecoveryError as exc:
            raise ApiError(409, "recovery_state", str(exc)) from exc

    @app.get("/v1/recovery/queue")
    def recovery_queue(request: Request, payer: str | None = None, status: str | None = None, limit: int = 200,
                       offset: int = 0, site: int | None = None, user: User = Depends(require_role("viewer"))):
        """Denied claims, most urgent first: deadline, then expected recovery, then amount. `total`, `at_stake` and
        `payers` describe every claim that matches the filters, not only the page."""
        sites = branches.narrow(branches.scope_of(request, user, ("recovery",)), site)
        rows = guarded(lambda: service(request).queue(user.tenant_id, payer, status, limit=None, sites=sites))
        start = max(0, offset)
        return {"claims": rows[start:start + max(1, min(limit, 1000))], "total": len(rows),
                "at_stake": round(sum(r["at_stake"] for r in rows), 2), "payers": sorted({r["payer"] for r in rows})}

    @app.get("/v1/recovery/summary")
    def recovery_summary(request: Request, site: int | None = None, user: User = Depends(require_role("viewer"))):
        sites = branches.narrow(branches.scope_of(request, user, ("recovery",)), site)
        return guarded(lambda: service(request).summary(user.tenant_id, sites))

    @app.get("/v1/recovery/patterns")
    def recovery_patterns(request: Request, min_total: float = 0.0, site: int | None = None,
                          user: User = Depends(require_role("viewer"))):
        """The same payer's same denial reason across claims: candidates for one bulk dispute."""
        sites = branches.narrow(branches.scope_of(request, user, ("recovery",)), site)
        return {"patterns": guarded(lambda: service(request).patterns(user.tenant_id, min_total, sites))}

    @app.post("/v1/recovery/claims/{claim_ref}/prepare", status_code=201)
    def prepare(claim_ref: str, request: Request, background: BackgroundTasks,
                user: User = Depends(require_role("operator"))):
        """Run the agent for the claim's next round; the package is a draft until a person approves it. The rules make
        it at once; with a language model, `refining` says the model is improving it in the background."""
        branches.guard_claim(request, user, claim_ref)
        svc = service(request)
        row = guarded(lambda: svc.prepare(user.tenant_id, claim_ref, user.user_id))
        if svc.refiner is None:
            return row
        background.add_task(svc.refine, user.tenant_id, claim_ref, row["id"], user.user_id)
        return {**row, "refining": True}

    @app.get("/v1/recovery/packages/{package_id}")
    def get_package(package_id: int, request: Request, user: User = Depends(require_role("viewer"))):
        branches.guard_package(request, user, package_id)
        return guarded(lambda: service(request).get(user.tenant_id, package_id))

    @app.post("/v1/recovery/packages/{package_id}/{action}")
    def review(package_id: int, action: Literal["approve", "reject", "sent"], request: Request, body: ReviewIn | None = None,
               user: User = Depends(require_role("operator"))):
        b = body or ReviewIn()
        branches.guard_package(request, user, package_id)
        with request.app.state.sessions() as db:
            four_eyes = four_eyes_on(db, user.tenant_id)
        return guarded(lambda: service(request).review(user.tenant_id, package_id, action, user.user_id, b.note,
                                                        b.letter_en, b.letter_ar, b.sent_on, four_eyes=four_eyes))

    @app.post("/v1/recovery/claims/{claim_ref}/responses", status_code=201)
    def record_response(claim_ref: str, body: AnswerIn, request: Request, user: User = Depends(require_role("operator"))):
        """The payer's answer to the last package sent for this claim."""
        items = [i.model_dump() for i in body.items]
        branches.guard_claim(request, user, claim_ref)
        return guarded(lambda: service(request).record_response(user.tenant_id, claim_ref, body.decided_on, items, user.user_id))
