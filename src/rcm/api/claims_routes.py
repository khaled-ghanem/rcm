"""Claims routes: load the hospital's claims, approvals, coverage and documents; check a claim before it goes.

Reading and checking need viewer; loading data needs operator (the claims team); deleting a claim needs admin. A claim
can be checked by reference (stored) or sent as JSON (`POST /v1/claims/check`), which stores nothing. A sandbox tenant
refuses real data with 409 `sandbox_tenant`; files go through `.../upload` (Excel or CSV, up to 50 MB).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any, Literal

from fastapi import Depends, FastAPI, File, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.concurrency import run_in_threadpool

from rcm.adapters import nphies
from rcm.admin import branches
from rcm.api.security import ApiError, User, require_role
from rcm.claims import ingest
from rcm.claims.service import ClaimsService, NotFound
from rcm.db.crypto import MissingKey
from rcm.jsonutil import json_safe
from rcm.world import kb

MAX_CLAIMS_FILE = 50_000_000
DocType = Literal["clinical_note", "radiology_request", "treatment_plan", "consultant_report", "lab_result",
                  "discharge_summary", "operative_report", "other"]


class ItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seq: int | None = Field(default=None, ge=1)
    service_code: str = Field(min_length=1, max_length=64)
    service_name: str | None = Field(default=None, max_length=300)
    service_category: str | None = Field(default=None, max_length=64)
    sbs_code: str | None = Field(default=None, max_length=16)  # the SBS code to be sent to NPHIES
    quantity: float = Field(gt=0, le=10_000)
    unit_price: float | None = Field(default=None, ge=0)
    amount: float | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _price(self) -> ItemIn:
        if self.unit_price is None and self.amount is None:
            raise ValueError("unit_price or amount is required")
        return self


class DocumentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    doc_type: DocType
    title: str | None = Field(default=None, max_length=300)
    text: str = Field(min_length=1, max_length=100_000)
    attached: bool = True  # sent with the claim (False: in the record only)


class ClaimIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim_ref: str | None = Field(default=None, max_length=64)
    payer: str = Field(min_length=1, max_length=200)
    member_id: str | None = Field(default=None, max_length=100)  # hashed with the tenant's key, never stored
    encounter_type: Literal["outpatient", "emergency", "inpatient"] = "outpatient"
    department: str | None = Field(default=None, max_length=200)
    service_date: date
    submitted_on: date | None = None  # the planned submission date (default today)
    pa_refs: list[str] = Field(default_factory=list, max_length=20)
    diagnoses: list[str] = Field(default_factory=list, max_length=30)
    items: list[ItemIn] = Field(min_length=1, max_length=200)
    documents: list[DocumentIn] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def _unique_items(self) -> ClaimIn:
        seqs = [i.seq or n for n, i in enumerate(self.items, start=1)]
        if len(set(seqs)) != len(seqs):
            raise ValueError("item numbers (seq) must be unique")
        if self.submitted_on and self.submitted_on < self.service_date:
            raise ValueError("submitted_on is before service_date")
        return self


class StoredDocumentIn(DocumentIn):
    title: str = Field(min_length=1, max_length=300)


def register_claims_routes(app: FastAPI) -> None:
    def service(request: Request) -> ClaimsService:
        return request.app.state.claims

    def guarded(call: Callable[[], Any]) -> Any:
        try:
            return json_safe(call())
        except kb.SandboxConflict as exc:
            raise ApiError(409, "sandbox_tenant", str(exc)) from exc
        except (NotFound, kb.NotFound) as exc:
            raise ApiError(404, "not_found", "Claim not found") from exc
        except kb.KbError as exc:
            raise ApiError(422, "invalid_upload", str(exc)) from exc
        except MissingKey as exc:
            raise ApiError(503, "data_key", str(exc)) from exc

    @app.get("/v1/claims")
    def list_claims(request: Request, payer: str | None = None, state: Literal["draft", "answered", "cut"] | None = None,
                    q: str | None = None, limit: int = 100, offset: int = 0, site: int | None = None,
                    user: User = Depends(require_role("viewer"))):
        sites = branches.narrow(branches.scope_of(request, user, ("claims", "recovery")), site)
        return guarded(lambda: service(request).list_claims(user.tenant_id, payer, state, q, max(1, min(limit, 500)),
                                                            max(0, offset), sites))

    @app.post("/v1/claims/check")
    def check_claim(body: ClaimIn, request: Request, as_of: date | None = None,
                    user: User = Depends(require_role("viewer"))):
        """Check a claim sent as JSON against what is on file (approvals, contract, coverage, history). Nothing is
        stored."""
        return guarded(lambda: service(request).check_payload(user.tenant_id, body.model_dump(), as_of))

    @app.post("/v1/claims/upload", status_code=201)
    async def upload(request: Request, kind: Literal["claims", "approvals", "coverage", "nphies"], file: UploadFile = File(...),
                     replace: bool = False, site_id: int | None = None, user: User = Depends(require_role("operator"))):
        """Claims (one row per item, answers optional), approvals or coverage, as Excel or CSV with ISO dates; or
        `nphies`: the payers' answers and information requests as NPHIES FHIR JSON (rcm.adapters.nphies)."""
        content = await file.read(MAX_CLAIMS_FILE + 1)
        if len(content) > MAX_CLAIMS_FILE:
            raise ApiError(413, "payload_too_large", "The file is larger than 50 MB")
        sessions, secret = request.app.state.sessions, request.app.state.settings.hash_secret
        scope = branches.scope_of(request, user, ("claims", "recovery"))
        site = None
        if kind == "claims":  # claims belong to a branch; approvals and coverage are the member's, hospital-wide
            with sessions() as db:
                site = branches.upload_site(db, user.tenant_id, scope, site_id)

        def run() -> dict:
            if kind == "nphies":
                return nphies.import_messages(sessions, user.tenant_id, user.user_id, content, scope)
            frame = ingest.read_table(content, file.filename or "")
            if kind == "claims":
                return ingest.ingest_claims(sessions, user.tenant_id, user.user_id, frame, secret, replace, site, scope)
            if kind == "approvals":
                return ingest.ingest_approvals(sessions, user.tenant_id, user.user_id, frame, secret)
            return ingest.ingest_coverage(sessions, user.tenant_id, user.user_id, frame, secret)

        return {"kind": kind, **await run_in_threadpool(guarded, run)}  # parsing a large file must not block the loop

    @app.get("/v1/claims/{claim_ref}")
    def get_claim(claim_ref: str, request: Request, user: User = Depends(require_role("viewer"))):
        branches.guard_claim(request, user, claim_ref)
        return guarded(lambda: service(request).get_claim(user.tenant_id, claim_ref))

    @app.delete("/v1/claims/{claim_ref}", status_code=204)
    def delete_claim(claim_ref: str, request: Request, user: User = Depends(require_role("admin"))):
        branches.guard_claim(request, user, claim_ref)
        guarded(lambda: service(request).delete_claim(user.tenant_id, user.user_id, claim_ref))

    @app.post("/v1/claims/{claim_ref}/check")
    def check_stored(claim_ref: str, request: Request, as_of: date | None = None,
                     user: User = Depends(require_role("viewer"))):
        """Check a stored claim: a draft as of today, an answered claim as of its submission (what was knowable then)."""
        branches.guard_claim(request, user, claim_ref)
        return guarded(lambda: service(request).check(user.tenant_id, claim_ref, as_of))

    @app.post("/v1/claims/{claim_ref}/documents", status_code=201)
    def add_document(claim_ref: str, body: StoredDocumentIn, request: Request,
                     user: User = Depends(require_role("operator"))):
        """A document's text for a stored claim, split into sections at blank lines; `attached` marks it as sent."""
        branches.guard_claim(request, user, claim_ref)
        return guarded(lambda: ingest.add_document(request.app.state.sessions, user.tenant_id, user.user_id, claim_ref,
                                                   body.doc_type, body.title, body.text, body.attached))
