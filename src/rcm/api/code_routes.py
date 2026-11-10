"""Code routes: one search over ICD-10-AM and SBS V3, each catalogue's validity, and the review queue of a hospital's
internal codes.

Reading needs viewer; proposing and deciding mappings need operator (the coding team). A suggestion never overwrites a
person's decision, and only codes active in SBS V3 can be confirmed.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any, Literal

from fastapi import Depends, FastAPI, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from rcm.codes import mapping
from rcm.codes import search as code_search
from rcm.codes.matcher import default_matcher
from rcm.codes.sbs import catalog
from rcm.jsonutil import json_safe
from rcm.platform.clinical_text import bind
from rcm.platform.errors import ApiError
from rcm.platform.identity import User, require_role
from rcm.recovery_agent.factory import model_clients


class ServiceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    internal_code: str = Field(min_length=1, max_length=64)
    internal_name: str = Field(min_length=1, max_length=300)
    category: str | None = Field(default=None, max_length=64)
    lines: int = Field(default=0, ge=0)


class SuggestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[ServiceIn] = Field(default_factory=list, max_length=mapping.MAX_ITEMS)
    from_claims: bool = False  # every service the tenant's stored claims bill
    rerank: bool = False  # let the configured language model choose among the candidates


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["confirmed", "rejected"]
    codes: list[str] = Field(default_factory=list, max_length=12)


def register_code_routes(app: FastAPI) -> None:
    def guarded(call: Callable[[], Any]) -> Any:
        try:
            return json_safe(call())
        except mapping.MappingError as exc:
            raise ApiError(422, "invalid_mapping", str(exc)) from exc
        except LookupError as exc:
            raise ApiError(404, "not_found", "Mapping not found") from exc

    @app.get("/v1/codes/search")
    async def search_codes(request: Request, q: str, system: Literal["icd10am", "sbs"] = "icd10am",
                           category: str | None = None, limit: int = 5, user: User = Depends(require_role("viewer"))):
        """ICD-10-AM diagnoses or SBS V3 services for a phrase, each with its official English description."""
        path = request.app.state.settings.icd_catalog_path
        try:  # the first ICD search of a process builds the index (seconds): off the event loop
            return await run_in_threadpool(code_search.suggest, q, system, path, max(1, min(limit, 25)), category)
        except code_search.CatalogMissing as exc:
            raise ApiError(503, "icd_catalog", str(exc)) from exc

    @app.get("/v1/codes/icd/{code}")
    def get_icd(code: str, request: Request, user: User = Depends(require_role("viewer"))):
        """Is the ICD-10-AM code assignable (a leaf), or a category that needs its subdivision; what it means."""
        try:
            return code_search.validate_icd(code, request.app.state.settings.icd_catalog_path)
        except code_search.CatalogMissing as exc:
            raise ApiError(503, "icd_catalog", str(exc)) from exc

    @app.get("/v1/codes/sbs/search")
    def search_sbs(q: str, category: str | None = None, limit: int = 10, user: User = Depends(require_role("viewer"))):
        """Ranked SBS V3 candidates for a service name (a person chooses)."""
        matcher = default_matcher()
        cands = matcher.search(q[:300], category, k=max(1, min(limit, 25)))
        return {"query": q, "confidence": matcher.confidence(cands), "candidates": [c.as_dict() for c in cands]}

    @app.get("/v1/codes/sbs/{code}")
    def get_sbs(code: str, on: date | None = None, user: User = Depends(require_role("viewer"))):
        """Is the code valid for a service on `on` (SBS V3 is mandatory from 2026-01-01), and what it means."""
        return catalog().validate(code, on)

    @app.get("/v1/codes/mappings")
    def list_mappings(request: Request, status: str | None = None, q: str | None = None, limit: int = 100,
                      offset: int = 0, user: User = Depends(require_role("viewer"))):
        return guarded(lambda: mapping.list_mappings(request.app.state.sessions, user.tenant_id, status, q,
                                                     max(1, min(limit, 500)), max(0, offset)))

    @app.post("/v1/codes/mappings/suggest")
    async def suggest(body: SuggestIn, request: Request, user: User = Depends(require_role("operator"))):
        """Propose SBS codes for internal services (sent, or taken from the stored claims). Decisions stay."""
        sessions = request.app.state.sessions
        client = bind(model_clients(request.app.state.settings)[0], user.tenant_id) if body.rerank else None

        def run() -> dict:
            items = [i.model_dump() for i in body.items]
            if body.from_claims:
                items += mapping.services_from_claims(sessions, user.tenant_id)
            if not items:
                raise mapping.MappingError("no services to map: send items or from_claims=true")
            return mapping.suggest(sessions, user.tenant_id, user.user_id, items, default_matcher(), client)

        return await run_in_threadpool(guarded, run)

    @app.put("/v1/codes/mappings/{internal_code}")
    def decide(internal_code: str, body: DecisionIn, request: Request, user: User = Depends(require_role("operator"))):
        return guarded(lambda: mapping.decide(request.app.state.sessions, user.tenant_id, user.user_id, internal_code,
                                              body.status, body.codes, catalog()))
