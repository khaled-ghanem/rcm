"""Claims routes: load the hospital's claims, approvals, coverage and documents; check a claim before it goes.

Reading and checking need viewer; loading data needs operator (the claims team); deleting a claim needs admin. A claim
can be checked by reference (stored) or sent as JSON (`POST /v1/claims/check`), which stores nothing. A sandbox tenant
refuses real data with 409 `sandbox_tenant`; files go through `.../upload` (Excel or CSV, up to 50 MB).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any, Literal

from fastapi import Depends, FastAPI, File, Form, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from rcm.adapters import nphies
from rcm.admin import branches
from rcm.batch import storage
from rcm.claims import ingest, mapping
from rcm.claims.service import ClaimsService, NotFound
from rcm.config.settings import secret_value
from rcm.db.crypto import MissingKey
from rcm.db.models import AuditLog
from rcm.db.world_models import UploadProfile
from rcm.jsonutil import json_safe
from rcm.platform.errors import ApiError
from rcm.platform.identity import User, require_role
from rcm.platform.privacy.policy import require_processing
from rcm.recovery_agent import outcomes
from rcm.recovery_agent.triage import paper_path
from rcm.world import kb

MAX_CLAIMS_FILE = 50_000_000


class NeedsMapping(Exception):
    """The sheet is not in our layout and the mapper is not sure: the person confirms the columns first."""

    def __init__(self, proposal: mapping.Proposal) -> None:
        super().__init__("mapping needed")
        self.proposal = proposal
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
    # dental lines: the tooth by its FDI number and the surfaces treated, checked before the claim goes
    tooth: str | None = Field(default=None, max_length=40)
    surface: str | None = Field(default=None, max_length=40)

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
        meter = request.app.state.meter
        require_processing(request.app.state.sessions, request.app.state.settings, user.tenant_id)
        hold = meter.begin(user.tenant_id, "claims", user.user_id,
                           {"body": body.model_dump(mode="json"), "as_of": str(as_of) if as_of else None},
                           len(body.items), request.headers.get("idempotency-key"), site_id=user.site_id,
                           key_id=user.key_id,
                           subjects=[body.member_id] if body.member_id else [])
        if hold.replay is not None:
            return hold.replay
        try:
            result = guarded(lambda: service(request).check_payload(user.tenant_id, body.model_dump(), as_of))
            model = result.get("model") or {}
            meter.complete(hold, result, model.get("version"))
            return result
        except Exception:
            meter.fail(hold)
            raise

    def saved_profile(db, tenant: str, kind: str, signature: str) -> UploadProfile | None:
        return db.scalar(select(UploadProfile).where(UploadProfile.tenant_id == tenant, UploadProfile.kind == kind,
                                                     UploadProfile.signature == signature))

    async def read_upload(file: UploadFile) -> bytes:
        content = await file.read(MAX_CLAIMS_FILE + 1)
        if len(content) > MAX_CLAIMS_FILE:
            raise ApiError(413, "payload_too_large", "The file is larger than 50 MB")
        return content

    def mapped(exc: Exception) -> ApiError:
        return ApiError(422, "invalid_upload", str(exc))

    @app.post("/v1/claims/upload/preview")
    async def upload_preview(request: Request, kind: Literal["claims", "approvals", "coverage", "responses"],
                             file: UploadFile = File(...),
                             user: User = Depends(require_role("operator"))):
        """Which of the sheet's columns is each of our fields, the date order, and the first rows (identifiers masked)
        to confirm it: nothing is stored. A layout this organization confirmed before is recognized by its headers."""
        content = await read_upload(file)

        def run() -> dict:
            try:
                frame = ingest.read_table(content, file.filename or "", keep_headers=True, kind=kind)
                with request.app.state.sessions() as db:
                    sig = mapping.signature([str(c) for c in frame.columns])
                    row = saved_profile(db, user.tenant_id, kind, sig)
                    saved = {"mapping": row.mapping.get("fields", {}), "date_order": row.mapping.get("date_order"),
                             "name": row.name} if row is not None else None
                proposal = mapping.propose(frame, kind, saved)
            except (kb.KbError, mapping.MappingError) as exc:
                raise mapped(exc) from exc
            return {**proposal.as_dict(), "columns": [str(c) for c in frame.columns], "rows": len(frame),
                    "sample": mapping.sample(frame, proposal)}

        return await run_in_threadpool(run)

    @app.post("/v1/claims/upload", status_code=201)
    async def upload(request: Request, kind: Literal["claims", "approvals", "coverage", "nphies", "responses"],
                     file: UploadFile = File(...),
                     replace: bool = False, site_id: int | None = None, fields: str | None = Form(default=None),
                     date_order: Literal["ISO", "DMY", "MDY"] | None = Form(default=None),
                     profile_name: str | None = Form(default=None, max_length=120),
                     user: User = Depends(require_role("operator"))):
        """Claims (one row per item, answers optional), approvals or coverage, as Excel or CSV; or `nphies`: the
        payers' answers and information requests as NPHIES FHIR JSON (rcm.adapters.nphies). A sheet in our template
        loads as it is; any other layout loads through the column mapper: `fields` ({our field: their column}, as JSON)
        and `date_order` as the person confirmed them (saved under `profile_name` for next time), else a layout saved
        before, else the mapper's own proposal when it has no doubt; otherwise 422 `mapping_needed`."""
        content = await read_upload(file)
        sessions, secret = request.app.state.sessions, secret_value(request.app.state.settings.hash_secret)
        scope = branches.scope_of(request, user, ("claims", "recovery"))
        site = None
        if kind == "claims":  # claims belong to a branch; approvals and coverage are the member's, hospital-wide
            with sessions() as db:
                site = branches.upload_site(db, user.tenant_id, scope, site_id)

        def canonical() -> tuple:
            """The sheet in our layout, and what the mapper did (None when it was already ours)."""
            plain = ingest.read_table(content, file.filename or "", kind=kind)
            required = {"claims": ingest.CLAIM_REQUIRED, "approvals": ingest.APPROVAL_REQUIRED,
                        "coverage": ingest.COVERAGE_REQUIRED, "responses": ("claim_ref", "item_seq", "outcome", "decided_on")}[kind]
            if fields is None and set(required) <= set(plain.columns):
                return mapping.tidy(plain, kind), None
            raw = ingest.read_table(content, file.filename or "", keep_headers=True, kind=kind)
            sig = mapping.signature([str(c) for c in raw.columns])
            if fields is not None:
                try:
                    chosen = json.loads(fields)
                except ValueError as exc:
                    raise mapping.MappingError("fields must be JSON") from exc
                if not isinstance(chosen, dict) or not all(isinstance(v, str) for v in chosen.values()):
                    raise mapping.MappingError("fields must map our field names to column names")
                chosen = {f: c for f, c in chosen.items() if f in mapping.SYNONYMS[kind]}
                order = date_order or mapping.detect_dates(raw, [chosen[f] for f in mapping.DATES[kind] if f in chosen])
                return mapping.apply(raw, kind, chosen, order), {"fields": chosen, "date_order": order, "signature": sig,
                                                                 "save": True}
            with sessions() as db:
                row = saved_profile(db, user.tenant_id, kind, sig)
                saved = {"mapping": row.mapping.get("fields", {}), "date_order": row.mapping.get("date_order"),
                         "name": row.name} if row is not None else None
            proposal = mapping.propose(raw, kind, saved)
            if not proposal.ready:
                raise NeedsMapping(proposal)
            return mapping.apply(raw, kind, proposal.mapping, proposal.date_order), {
                "fields": proposal.mapping, "date_order": proposal.date_order, "signature": sig, "save": saved is not None}

        def remember(how: dict) -> None:
            """Keep the confirmed layout so the same headers load with no question next time."""
            with sessions() as db:
                row = saved_profile(db, user.tenant_id, kind, how["signature"])
                if row is None:
                    name = (profile_name or "").strip() or f"{kind} {datetime.now(UTC):%Y-%m-%d}"
                    row = UploadProfile(tenant_id=user.tenant_id, kind=kind, name=name[:120], signature=how["signature"],
                                        mapping={}, created_by=user.user_id)
                    db.add(row)
                    db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="upload_profile_saved",
                                    object_type="upload_profile", object_id=name[:60]))
                elif profile_name and profile_name.strip():
                    row.name = profile_name.strip()[:120]
                row.mapping = {"fields": how["fields"], "date_order": how["date_order"]}
                row.used_at = datetime.now(UTC)
                db.commit()

        def run() -> dict:
            if kind == "nphies":
                return nphies.import_messages(sessions, user.tenant_id, user.user_id, content, scope, secret)
            try:
                frame, how = canonical()
            except mapping.MappingError as exc:
                raise kb.KbError(str(exc)) from exc
            out = load(frame)
            if frame.attrs.get("left_out"):  # blank rows, totals and credit lines left out; lines under merged cells
                out = {**out, "left_out": frame.attrs["left_out"]}
            if how is not None and how["save"]:
                remember(how)
            if how is None:  # our own template: loaded as it is
                return out
            return {**out, "mapped": {"fields": how["fields"], "date_order": how["date_order"]}}

        def load(frame) -> dict:
            if kind == "responses":  # the payers' answers to what was sent: each claim's next round
                return outcomes.load_responses(request.app.state.recovery, sessions, user.tenant_id, user.user_id, frame, scope)
            if kind == "claims":
                return ingest.ingest_claims(sessions, user.tenant_id, user.user_id, frame, secret, replace, site, scope)
            if kind == "approvals":
                return ingest.ingest_approvals(sessions, user.tenant_id, user.user_id, frame, secret)
            return ingest.ingest_coverage(sessions, user.tenant_id, user.user_id, frame, secret)

        try:
            return {"kind": kind, **await run_in_threadpool(guarded, run)}  # parsing must not block the loop
        except NeedsMapping as exc:
            missing = exc.proposal.missing
            message = f"missing column(s): {', '.join(missing)}" if missing else "Confirm which column is which field"
            raise ApiError(422, "mapping_needed", message, [exc.proposal.as_dict()]) from exc

    @app.get("/v1/claims/{claim_ref}")
    def get_claim(claim_ref: str, request: Request, user: User = Depends(require_role("viewer"))):
        branches.guard_claim(request, user, claim_ref)
        return guarded(lambda: service(request).get_claim(user.tenant_id, claim_ref))

    @app.delete("/v1/claims/{claim_ref}", status_code=204)
    def delete_claim(claim_ref: str, request: Request, user: User = Depends(require_role("admin"))):
        branches.guard_claim(request, user, claim_ref)
        refs = guarded(lambda: service(request).delete_claim(user.tenant_id, user.user_id, claim_ref))
        papers = request.app.state.triage.data_dir if hasattr(request.app.state, "triage") else None
        for ref in refs or []:  # the papers' own files (kept for the portal PDF) go with the claim
            if papers is not None:
                storage.remove_file(paper_path(papers, user.tenant_id, ref))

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
