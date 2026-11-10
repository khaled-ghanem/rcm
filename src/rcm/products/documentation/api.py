"""Dictation routes: a doctor's recording or text to a coded clinical form, the approval, and the check before sending.

| Method & path | Role |
|---|---|
| POST /v1/dictation/process (multipart: file and/or text, payer, department, member_id, provider_id, language) | operator |
| GET /v1/dictation/encounters, GET /v1/dictation/encounters/{id} | viewer |
| POST /v1/dictation/encounters/{id}/approve-and-predict | operator |
| GET /v1/dictation/encounters/{id}/claims; POST /v1/dictation/encounters/{id}/link {claim_ref} | viewer / operator |
| GET /v1/dictation/samples, POST /v1/dictation/samples/upload (multipart, replace=) | operator / admin |

Processing and approving are metered like prior_auth's scoring and the claim check (rcm.platform.metering: one unit
per call, the organization's per-minute and monthly limits); every key call also counts in the key's own minute.

Processing runs the speech and language models (seconds on a GPU, a minute or more on a CPU), so it runs off the event
loop and has its own rate limit (`RCM_DICTATION_PER_MINUTE`). With `RCM_DICTATION_ASYNC=1` (CPU servers) `process`
answers 202 with the encounter `processing` and the work, like a high-risk necessity note, continues in the background;
the page polls the encounter.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from rcm.claims.ingest import read_table
from rcm.db.aliases import load_aliases
from rcm.db.crypto import MissingKey
from rcm.dictation import store
from rcm.dictation.link import ClaimNotFound, NotApproved, claims_for, link_to_claim
from rcm.dictation.service import MAX_AUDIO_BYTES, DictationError, NotFound
from rcm.jsonutil import json_safe
from rcm.platform.errors import ApiError
from rcm.platform.identity import User, require_role
from rcm.services.s3_storage import StoreError
from rcm.subscriptions.access import tenant_access
from rcm.world.kb import KbError, SandboxConflict

MAX_SAMPLE_FILE = 20_000_000


class ProcedureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=16)
    quantity: float = Field(default=1, gt=0, le=10_000)
    amount: float = Field(default=0, ge=0, le=10_000_000)


class ApproveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    clinical_form: dict[str, str] | None = None
    diagnoses: list[str] = Field(default_factory=list, max_length=12)
    procedures: list[ProcedureIn] = Field(default_factory=list, max_length=30)
    payer: str | None = Field(default=None, max_length=200)
    department: str | None = Field(default=None, max_length=200)
    age_years: float | None = Field(default=None, ge=0, le=120)
    lang: Literal["en", "ar"] = "en"


class LinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim_ref: str = Field(min_length=1, max_length=64)


def register_dictation_routes(app: FastAPI, get_db: Callable) -> None:
    def service(request: Request):
        return request.app.state.dictation

    def guarded(call: Callable[[], Any]) -> Any:
        try:
            return json_safe(call())
        except DictationError as exc:
            raise ApiError(422, "invalid_dictation", str(exc)) from exc
        except NotFound as exc:
            raise ApiError(404, "not_found", "Encounter not found") from exc
        except SandboxConflict as exc:
            raise ApiError(409, "sandbox_tenant", str(exc)) from exc
        except KbError as exc:
            raise ApiError(422, "invalid_upload", str(exc)) from exc
        except MissingKey as exc:
            raise ApiError(503, "data_key", str(exc)) from exc
        except StoreError as exc:
            raise ApiError(503, "storage", "The file store is not reachable") from exc

    def metered(request: Request, user: User, operation: str, call: Callable[[], Any]) -> Any:
        """Reserve one unit, then settle it when the call succeeds or release it when it fails."""
        meter = request.app.state.meter
        hold = meter.begin(user.tenant_id, "documentation", user.user_id, {"operation": operation}, 1, None,
                           site_id=user.site_id, key_id=user.key_id)
        try:
            out = call()
        except BaseException:
            meter.fail(hold)
            raise
        meter.complete(hold, {})
        return out

    @app.post("/v1/dictation/process", status_code=201)
    async def process(request: Request, background: BackgroundTasks, file: UploadFile | None = File(default=None),
                      text: str | None = Form(default=None),
                      payer: str | None = Form(default=None), department: str | None = Form(default=None),
                      member_id: str | None = Form(default=None), provider_id: str | None = Form(default=None),
                      language: str | None = Form(default=None), user: User = Depends(require_role("operator"))):
        """Audio and/or text -> transcription -> English clinical form -> ICD-10-AM and SBS suggestions (none approved)."""
        request.app.state.dictation_limiter.check(user.user_id)
        audio = await file.read(MAX_AUDIO_BYTES + 1) if file is not None else None
        if audio is not None and len(audio) > MAX_AUDIO_BYTES:
            raise ApiError(413, "payload_too_large", "The recording is larger than 25 MB")
        lang = language if language in ("ar", "en") else None
        dictation = service(request)
        fields: dict[str, Any] = {"text": text, "audio": audio or None, "filename": file.filename if file else None,
                                  "payer": payer, "department": department, "member_id": member_id,
                                  "provider_id": provider_id}
        if not request.app.state.settings.dictation_async:
            return await run_in_threadpool(metered, request, user, "process", lambda: guarded(lambda: dictation.process(
                user.tenant_id, user.user_id, language=lang, **fields)))
        started = await run_in_threadpool(metered, request, user, "process", lambda: guarded(
            lambda: dictation.start(user.tenant_id, user.user_id, **fields)))
        background.add_task(dictation.complete, started["encounter_id"], audio=fields["audio"], language=lang)
        return JSONResponse(jsonable_encoder(started), status_code=202)

    @app.get("/v1/dictation/encounters")
    def list_encounters(request: Request, limit: int = 50, user: User = Depends(require_role("viewer"))):
        return guarded(lambda: {"encounters": service(request).list(user.tenant_id, max(1, min(limit, 200)))})

    @app.get("/v1/dictation/encounters/{encounter_id}")
    def get_encounter(encounter_id: str, request: Request, user: User = Depends(require_role("viewer"))):
        return guarded(lambda: service(request).get(user.tenant_id, encounter_id))

    @app.post("/v1/dictation/encounters/{encounter_id}/approve-and-predict")
    async def approve(encounter_id: str, body: ApproveIn, request: Request, background: BackgroundTasks,
                      user: User = Depends(require_role("operator")), db=Depends(get_db)):
        """Save the doctor's form and ticked codes, then run the pre-submission check (and the necessity note if risky)."""
        aliases = load_aliases(db, user.tenant_id)
        dictation = service(request)
        defer = bool(request.app.state.settings.dictation_async)
        out = await run_in_threadpool(metered, request, user, "approve", lambda: guarded(lambda: dictation.approve_and_predict(
            user.tenant_id, user.user_id, encounter_id, form=body.clinical_form, diagnoses=body.diagnoses,
            procedures=[p.model_dump() for p in body.procedures], payer=body.payer, department=body.department,
            age_years=body.age_years, lang=body.lang, aliases=aliases, defer_note=defer)))
        if (out.get("necessity_note") or {}).get("source") == "pending":
            background.add_task(dictation.write_note, user.tenant_id, encounter_id)
        return out

    def needs_claims(request: Request, tenant_id: str) -> None:
        """A note joins a claim only where the hospital works with claims (Claim Check or Denial Recovery)."""
        with request.app.state.sessions() as db:
            access = tenant_access(db, tenant_id)
        if not any(s in access and access[s].usable for s in ("claims", "recovery")):
            raise ApiError(403, "service_not_subscribed", "Linking a note to a claim needs Claim Check or Denial Recovery",
                           [{"services": ["claims", "recovery"]}])

    @app.get("/v1/dictation/encounters/{encounter_id}/claims")
    def encounter_claims(encounter_id: str, request: Request, user: User = Depends(require_role("viewer"))):
        """The patient's claims this dictation could join, the nearest service date first."""
        needs_claims(request, user.tenant_id)
        try:
            return {"claims": claims_for(request.app.state.sessions, user.tenant_id, encounter_id)}
        except LookupError as exc:
            raise ApiError(404, "not_found", "Encounter not found") from exc

    @app.post("/v1/dictation/encounters/{encounter_id}/link")
    def link(encounter_id: str, body: LinkIn, request: Request, user: User = Depends(require_role("operator"))):
        """Add the approved form to the claim as a clinical note (the claim check and the recovery agent then use it)."""
        needs_claims(request, user.tenant_id)
        try:
            return guarded(lambda: link_to_claim(request.app.state.sessions, user.tenant_id, user.user_id,
                                                 encounter_id, body.claim_ref))
        except NotApproved as exc:
            raise ApiError(409, "not_approved", str(exc)) from exc
        except ClaimNotFound as exc:
            raise ApiError(404, "claim_not_found", "No claim with that reference") from exc
        except LookupError as exc:
            raise ApiError(404, "not_found", "Encounter not found") from exc

    @app.get("/v1/dictation/samples")
    def samples(request: Request, user: User = Depends(require_role("operator"))):
        """The measuring set: real dictations an admin uploaded (or the synthetic ones of a sandbox)."""
        return guarded(lambda: store.sample_summary(request.app.state.sessions, user.tenant_id))

    @app.post("/v1/dictation/samples/upload", status_code=201)
    async def upload_samples(request: Request, file: UploadFile = File(...), replace: bool = False,
                             user: User = Depends(require_role("admin"))):
        content = await file.read(MAX_SAMPLE_FILE + 1)
        if len(content) > MAX_SAMPLE_FILE:
            raise ApiError(413, "payload_too_large", "The file is larger than 20 MB")

        def load() -> dict:
            frame = read_table(content, file.filename or "")
            return store.upload_samples(request.app.state.sessions, user.tenant_id, user.user_id, frame, replace)

        return await run_in_threadpool(guarded, load)
