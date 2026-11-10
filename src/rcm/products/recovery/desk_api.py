"""The claims physician's desk and its measures (docs/services/recovery.md, change plan index: C8-C9, C27-C28, C31-C36, C41,
C43-C44, C47, C49-C51).

| Method & path | Who | What |
|---|---|---|
| GET/POST /v1/recovery/claims/{ref}/items/{seq}/links | viewer / operator | the questions about a line; ask the treating doctor (the link and PIN answered once) |
| POST /v1/recovery/links/{id}/take, /close | the physician's desk | take the doctor's addendum (copied into the EMR) / confirm "not assessed" |
| POST /v1/recovery/links/{id}/revoke | operator | withdraw an open question |
| GET/POST /v1/recovery/clinicians, PUT /{id} | viewer / operator | the treating doctors' directory |
| GET /v1/ask/{token}; POST /open, /answer | anyone with the link and the PIN | the doctor's card and answer, no sign-in |
| POST /v1/recovery/claims/{ref}/items/{seq}/label | the physician's desk | the physician's verdict beside the reviewer's (C51) |
| GET /v1/recovery/queries.xlsx | viewer | the medical director's report (C41) |
| GET /v1/recovery/scorecard | viewer | what Teriaq prepared and the hospital sent, answered, won (C47) |
| GET /v1/recovery/prevention, .xlsx | viewer | where denials start, by team / department / doctor (C50) |
| GET /v1/recovery/cards[/{key}]; POST /cards, /cards/{key}/versions, .../approve, .../activate | viewer / desk | the criteria cards (C31) |
| POST /v1/recovery/cards/{key}/payer-criteria; DELETE /v1/recovery/payer-criteria/{id} | operator | a payer's own condition (C36) |
| PUT/DELETE /v1/owner/tenants/{id}/pilot; POST /pilot/purge | owner | the validation month and its deletion (C49) |
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from rcm.admin import branches, network
from rcm.api.owner_routes import require_owner
from rcm.config.settings import secret_value
from rcm.db.crypto import MissingKey
from rcm.db.models import AuditLog, Tenant
from rcm.db.world_models import Clinician, PayerCriterion
from rcm.jsonutil import json_safe
from rcm.platform.errors import ApiError, RateLimiter
from rcm.platform.identity import User, require_role
from rcm.platform.sandbox import is_sandbox, origins
from rcm.recovery_agent import cards, desk, rounds, triage
from rcm.subscriptions.access import desks_of
from rcm.subscriptions.roles import PHYSICIAN_DESK

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_PHOTO = 15 * 1024 * 1024  # a photo of a round sheet


class ClinicianIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=200)
    department: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=40)
    email: str | None = Field(default=None, max_length=200)


class ClinicianEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=2, max_length=200)
    department: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=40)
    email: str | None = Field(default=None, max_length=200)
    active: bool | None = None


class AskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    clinician_id: int | None = None
    clinician: ClinicianIn | None = None


class TakeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    emr_confirmed: bool = False


class SheetAnswerIn(BaseModel):
    """What the signed round sheet says for one question link, confirmed by the claims physician (C42)."""

    model_config = ConfigDict(extra="forbid")
    answers: list[dict[str, Any]] = Field(default_factory=list, max_length=20)
    words: str = Field(default="", max_length=1500)
    signed: bool = False


class PinIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pin: str = Field(min_length=4, max_length=12)


class AnswerOneIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=80)
    choice: Literal["present", "absent", "not_assessed", "other"]
    words: str | None = Field(default=None, max_length=500)
    value: str | None = Field(default=None, max_length=80)


class DoctorAnswerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pin: str = Field(min_length=4, max_length=12)
    answers: list[AnswerOneIn] = Field(default_factory=list, max_length=20)
    words: str | None = Field(default=None, max_length=1500)
    none_assessed: bool = False


class LabelIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verdict: Literal["agree", "ask", "valid"]


class CriterionIn(BaseModel):
    model_config = ConfigDict(extra="allow")  # a criterion carries its words and evidence in both languages
    key: str = Field(min_length=1, max_length=64)
    type: str = Field(min_length=1, max_length=32)
    en: str = Field(min_length=1, max_length=300)
    ar: str = Field(min_length=1, max_length=300)


class SourceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=2, max_length=300)
    edition: str | None = Field(default=None, max_length=100)
    section: str | None = Field(default=None, max_length=200)
    read_on: date | None = None


class VersionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    criteria: list[CriterionIn] = Field(min_length=1, max_length=20)
    groups: list[list[str]] | None = Field(default=None, max_length=10)
    sources: list[SourceIn] = Field(default_factory=list, max_length=20)
    note_en: str | None = Field(default=None, max_length=1000)
    note_ar: str | None = Field(default=None, max_length=1000)


class CardIn(VersionIn):
    key: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9-]*$")
    title_en: str = Field(min_length=2, max_length=200)
    title_ar: str = Field(min_length=2, max_length=200)
    words: list[list[str]] = Field(min_length=1, max_length=5)  # each list: one of these words in the service's name
    kinds: list[str] | None = Field(default=None, max_length=7)


class ApproveCardIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reviewer: str = Field(min_length=2, max_length=200)


class PayerCriterionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payer: str = Field(min_length=1, max_length=200)
    kind: Literal["diagnosis", "note"]
    text: str = Field(min_length=3, max_length=500)
    codes: list[str] = Field(default_factory=list, max_length=30)
    source: str = Field(min_length=3, max_length=500)


class PilotIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payers: list[str] = Field(min_length=1, max_length=10)
    starts_on: date
    ends_on: date


class PurgeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: str = Field(min_length=1, max_length=64)  # the organization's id, typed


def _xlsx(content: bytes, name_en: str, name_ar: str, lang: str) -> Response:
    name = name_ar if lang == "ar" else name_en
    quoted = quote(name)
    disposition = f"attachment; filename*=utf-8''{quoted}" if quoted != name else f'attachment; filename="{name}"'
    return Response(content, media_type=XLSX_TYPE, headers={"Content-Disposition": disposition})


def register_desk_routes(app: FastAPI) -> None:
    asking = RateLimiter(30, 300.0)  # the doctor's page, per address: a link is long, the PIN locks after five tries

    def triage_svc(request: Request) -> triage.TriageService:
        return request.app.state.triage

    def secret(request: Request) -> str:
        return secret_value(request.app.state.settings.hash_secret)

    def guard(call):
        try:
            return json_safe(call())
        except desk.DeskError as exc:
            status = {"privacy_retention_hold": 409, "not_found": 404, "wrong_pin": 403, "link_locked": 423, "emr_required": 422,
                      "invalid_answer": 422, "invalid_request": 422, "sandbox_tenant": 409,
                      "data_key": 503}.get(exc.code, 409)
            raise ApiError(status, exc.code, str(exc)) from exc
        except triage.NotDenied as exc:
            raise ApiError(404, "not_found", "No denied line with this claim and item") from exc
        except triage.NoPaperNeeded as exc:
            raise ApiError(409, "no_paper_needed", "This line does not wait for a paper") from exc
        except MissingKey as exc:
            raise ApiError(503, "data_key", str(exc)) from exc

    def physician_desk(request: Request, user: User) -> None:
        if PHYSICIAN_DESK not in desks_of(request.app.state.sessions, user):
            raise ApiError(403, "desk_role", "This is the claims physician's decision")

    def lines(request: Request, user: User) -> list[dict]:
        sites = branches.scope_of(request, user, ("recovery",))
        try:
            rows = triage_svc(request).items(user.tenant_id, sites)
        except MissingKey as exc:
            raise ApiError(503, "data_key", str(exc)) from exc
        with request.app.state.sessions() as db:
            pilot = triage.recovery_settings(db, user.tenant_id).get("pilot") or {}
        if pilot.get("payers"):
            rows = [x for x in rows if x["payer"] in pilot["payers"]]
        return desk.with_queries(rows)

    # ---- questions to the treating doctors (C9, C35, C43, C44) --------------------------------------------------------
    @app.get("/v1/recovery/claims/{claim_ref}/items/{seq}/links")
    def line_links(claim_ref: str, seq: int, request: Request, user: User = Depends(require_role("viewer"))):
        branches.guard_claim(request, user, claim_ref, ("recovery",))
        with request.app.state.sessions() as db:
            return guard(lambda: {"links": desk.line_links(db, user.tenant_id, claim_ref, seq)})

    @app.post("/v1/recovery/claims/{claim_ref}/items/{seq}/links", status_code=201)
    def ask_doctor(claim_ref: str, seq: int, body: AskIn, request: Request,
                   user: User = Depends(require_role("operator"))):
        """A question to the treating doctor: the link's token and the PIN are answered once and never kept."""
        branches.guard_claim(request, user, claim_ref, ("recovery",))
        made = guard(lambda: desk.create_link(
            request.app.state.sessions, triage_svc(request), user.tenant_id, claim_ref, seq, user.user_id,
            secret(request), clinician_id=body.clinician_id,
            clinician=body.clinician.model_dump() if body.clinician else None))
        base = (request.app.state.settings.app_url or "").rstrip("/")
        path = f"/ask/{made['token']}"
        return {**made, "path": path, "url": f"{base}{path}" if base else None}

    @app.post("/v1/recovery/links/{link_id}/take")
    def take_addendum(link_id: int, body: TakeIn, request: Request, user: User = Depends(require_role("operator"))):
        """The claims physician takes the doctor's late entry, once copied into the medical record."""
        physician_desk(request, user)
        return guard(lambda: desk.take(request.app.state.sessions, triage_svc(request), user.tenant_id, link_id,
                                       user.user_id, body.emr_confirmed))

    @app.post("/v1/recovery/links/{link_id}/close")
    def close_question(link_id: int, request: Request, user: User = Depends(require_role("operator"))):
        """The doctor said it was not assessed: the physician confirms the denial; the line is written off."""
        physician_desk(request, user)
        return guard(lambda: desk.close(request.app.state.sessions, triage_svc(request), request.app.state.recovery,
                                        user.tenant_id, link_id, user.user_id))

    @app.post("/v1/recovery/links/{link_id}/revoke")
    def revoke_question(link_id: int, request: Request, user: User = Depends(require_role("operator"))):
        return guard(lambda: desk.revoke(request.app.state.sessions, user.tenant_id, link_id, user.user_id))

    # ---- the printed round sheet (C42) -----------------------------------------------------------------------------
    def round_guard(call):
        try:
            return json_safe(call())
        except rounds.RoundError as exc:
            status = {"privacy_retention_hold": 409, "not_found": 404, "nothing_open": 409, "no_reader": 503, "unreadable": 422, "no_codes": 422,
                      "unsigned": 422, "invalid_answer": 422, "link_state": 409}.get(exc.code, 409)
            raise ApiError(status, exc.code, str(exc)) from exc
        except MissingKey as exc:
            raise ApiError(503, "data_key", str(exc)) from exc

    @app.get("/v1/recovery/rounds")
    def round_doctors(request: Request, user: User = Depends(require_role("viewer"))):
        """The treating doctors with open questions, for a sheet each."""
        with request.app.state.sessions() as db:
            return round_guard(lambda: {"doctors": rounds.waiting(db, user.tenant_id)})

    @app.get("/v1/recovery/rounds/{clinician_id}/sheet")
    def round_sheet(clinician_id: int, request: Request, lang: Literal["ar", "en"] = "ar",
                    user: User = Depends(require_role("operator"))):
        """One doctor's sheet as a printable page (the browser prints it); every question of their open links."""
        with request.app.state.sessions() as db:
            data = round_guard(lambda: rounds.sheet(db, user.tenant_id, clinician_id, secret(request)))
            db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="round_sheet_printed",
                            object_type="clinician", object_id=str(clinician_id), detail={"questions": len(data["rows"])}))
            db.commit()
        return {"html": rounds.html(data, lang), "questions": len(data["rows"])}

    @app.post("/v1/recovery/rounds/read")
    async def round_read(request: Request, photo: UploadFile = File(...), user: User = Depends(require_role("operator"))):
        """A photo of a signed sheet read for its ticks and signature; nothing is counted (the physician confirms each
        question) and the photo is not kept."""
        physician_desk(request, user)
        content = await photo.read(MAX_PHOTO + 1)
        if len(content) > MAX_PHOTO:
            raise ApiError(413, "payload_too_large", "The photo is larger than 15 MB")
        reading = await run_in_threadpool(lambda: round_guard(lambda: rounds.read_photo(content, secret(request),
                                                                                         user.tenant_id)))
        with request.app.state.sessions() as db:
            shown = round_guard(lambda: rounds.describe(db, user.tenant_id, reading))
            db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="round_sheet_read", object_type="photo",
                            object_id=rounds.photo_digest(content), detail={"questions": len(shown["answers"]),
                                                                            "signed": shown["signed"]}))
            db.commit()
        return shown

    @app.post("/v1/recovery/links/{link_id}/sheet-answer")
    def round_confirm(link_id: int, body: SheetAnswerIn, request: Request, user: User = Depends(require_role("operator"))):
        """The claims physician confirms what the signed sheet says for one question; the late entry then waits to be
        taken like a link's answer (copied into the medical record first)."""
        physician_desk(request, user)
        with request.app.state.sessions() as db:
            return round_guard(lambda: rounds.confirm(db, user.tenant_id, link_id, user.user_id, body.answers, body.words,
                                                      body.signed))

    @app.get("/v1/recovery/clinicians")
    def list_clinicians(request: Request, user: User = Depends(require_role("viewer"))):
        with request.app.state.sessions() as db:
            return {"clinicians": json_safe(desk.clinicians(db, user.tenant_id))}

    @app.post("/v1/recovery/clinicians", status_code=201)
    def add_clinician(body: ClinicianIn, request: Request, user: User = Depends(require_role("operator"))):
        with request.app.state.sessions() as db:
            if db.scalar(select(Clinician.id).where(Clinician.tenant_id == user.tenant_id, Clinician.name == body.name)):
                raise ApiError(409, "exists", "A doctor with this name is already in the directory")
            contact = {k: v for k, v in (("phone", body.phone), ("email", body.email)) if v}
            row = Clinician(tenant_id=user.tenant_id, name=body.name.strip(), department=body.department,
                            contact=contact or None, created_by=user.user_id)
            db.add(row)
            db.commit()
            return {"id": row.id, "name": row.name}

    @app.put("/v1/recovery/clinicians/{clinician_id}")
    def edit_clinician(clinician_id: int, body: ClinicianEdit, request: Request,
                       user: User = Depends(require_role("operator"))):
        with request.app.state.sessions() as db:
            row = db.get(Clinician, clinician_id)
            if row is None or row.tenant_id != user.tenant_id:
                raise ApiError(404, "not_found", "No such doctor in your directory")
            if body.name is not None:
                row.name = body.name.strip()
            if body.department is not None:
                row.department = body.department or None
            if body.active is not None:
                row.active = body.active
            if body.phone is not None or body.email is not None:
                contact = dict(row.contact or {})
                for k, v in (("phone", body.phone), ("email", body.email)):
                    if v is not None:
                        contact[k] = v
                row.contact = {k: v for k, v in contact.items() if v} or None
            db.commit()
            return {"id": row.id, "name": row.name}

    # ---- the doctor's page: no sign-in, the link and the PIN ---------------------------------------------------------
    def ask_row(request: Request, db, token: str):
        asking.check(network.client_ip(request) or "unknown")
        row = desk.find_link(db, token, secret(request))
        if row is None:
            raise ApiError(404, "invalid_link", "This link is not valid")
        return row

    @app.get("/v1/ask/{token}")
    def ask_peek(token: str, request: Request):
        """Whether the question is still open, before the PIN: nothing of the visit."""
        with request.app.state.sessions() as db:
            return json_safe(desk.peek(ask_row(request, db, token)))

    @app.post("/v1/ask/{token}/open")
    def ask_open(token: str, body: PinIn, request: Request):
        with request.app.state.sessions() as db:
            row = ask_row(request, db, token)
            return guard(lambda: desk.open_card(db, row, body.pin, secret(request)))

    @app.post("/v1/ask/{token}/answer")
    def ask_answer(token: str, body: DoctorAnswerIn, request: Request):
        with request.app.state.sessions() as db:
            row = ask_row(request, db, token)
            return guard(lambda: desk.answer_link(db, row, body.pin, secret(request),
                                                  [a.model_dump() for a in body.answers], body.words or "",
                                                  body.none_assessed))

    # ---- the reviewer's labels (C51) ---------------------------------------------------------------------------------
    @app.post("/v1/recovery/claims/{claim_ref}/items/{seq}/label", status_code=201)
    def label_line(claim_ref: str, seq: int, body: LabelIn, request: Request,
                   user: User = Depends(require_role("operator"))):
        """The claims physician's verdict on the reviewer's reading of the line: agree, ask the doctor, or valid."""
        physician_desk(request, user)
        branches.guard_claim(request, user, claim_ref, ("recovery",))
        return guard(lambda: desk.label(request.app.state.sessions, triage_svc(request), user.tenant_id, claim_ref, seq,
                                        body.verdict, user.user_id))

    # ---- reports ----------------------------------------------------------------------------------------------------
    @app.get("/v1/recovery/queries.xlsx")
    def director_report(request: Request, lang: Literal["en", "ar"] = "en",
                        user: User = Depends(require_role("viewer"))):
        """The medical director's report (C41): per department, questions waiting, unanswered 48 hours, money at risk."""
        content = desk.director_report(lines(request, user), lang)
        return _xlsx(content, "doctor_questions.xlsx", "استفسارات_الأطباء.xlsx", lang)

    @app.get("/v1/recovery/scorecard")
    def scorecard(request: Request, user: User = Depends(require_role("viewer"))):
        with request.app.state.sessions() as db:
            small = float(triage.recovery_settings(db, user.tenant_id)["small_sar"])
            return json_safe(desk.scorecard(db, user.tenant_id, small))

    def doctors_allowed(request: Request, user: User) -> bool:
        """By treating doctor only for the claims physicians and the administrator (C50)."""
        return user.role == "admin" or PHYSICIAN_DESK in desks_of(request.app.state.sessions, user)

    @app.get("/v1/recovery/prevention")
    def prevention(request: Request, by: Literal["team", "department", "doctor"] = "team",
                   user: User = Depends(require_role("viewer"))):
        if by == "doctor" and not doctors_allowed(request, user):
            raise ApiError(403, "desk_role", "Denials by treating doctor are for the claims physicians")
        return {"by": by, "groups": json_safe(desk.prevention(lines(request, user), by))}

    @app.get("/v1/recovery/prevention.xlsx")
    def prevention_book(request: Request, lang: Literal["en", "ar"] = "en",
                        user: User = Depends(require_role("viewer"))):
        words = triage.WORDS["ar" if lang == "ar" else "en"]["owner"]
        content = desk.prevention_book(lines(request, user), lang, doctors_allowed(request, user),
                                       lambda k: words.get(k, k))
        return _xlsx(content, "prevention_report.xlsx", "تقرير_المنع.xlsx", lang)

    # ---- the criteria cards (C31, C32, C36) -----------------------------------------------------------------------------
    def owner_console(request: Request, user: User) -> bool:
        platform = request.app.state.settings.platform_tenant
        return bool(platform) and user.tenant_id == platform and user.role == "admin"

    def editable(request: Request, user: User, card) -> None:
        """A shared card changes only from Teriaq's own organization; an organization's own card, by its physician."""
        if card.tenant_id is None and not owner_console(request, user):
            raise ApiError(403, "shared_card", "The shared library is changed by Teriaq's clinicians")
        if card.tenant_id is not None:
            physician_desk(request, user)

    def card_guard(call):
        try:
            return json_safe(call())
        except LookupError as exc:
            raise ApiError(404, "not_found", "No such card or version") from exc
        except cards.CardError as exc:
            raise ApiError(409, "card_lifecycle", str(exc)) from exc

    @app.get("/v1/recovery/cards")
    def list_cards(request: Request, user: User = Depends(require_role("viewer"))):
        physician_desk(request, user)
        with request.app.state.sessions() as db:
            return {"cards": json_safe(cards.listing(db, user.tenant_id))}

    @app.get("/v1/recovery/cards/{key}")
    def get_card(key: str, request: Request, user: User = Depends(require_role("viewer"))):
        physician_desk(request, user)
        with request.app.state.sessions() as db:
            def one() -> dict[str, Any]:
                card = cards.card_row(db, user.tenant_id, key)
                found = next(c for c in cards.listing(db, user.tenant_id) if c["key"] == card.key and
                             c["shared"] == (card.tenant_id is None))
                criteria = [{"id": p.id, "payer": p.payer, "kind": p.kind, "text": p.text, "codes": p.codes,
                             "source": p.source, "created_by": p.created_by, "created_at": p.created_at}
                            for p in db.scalars(select(PayerCriterion).where(
                                PayerCriterion.tenant_id == user.tenant_id, PayerCriterion.card_key == card.key,
                                PayerCriterion.active.is_(True)).order_by(PayerCriterion.payer))]
                return {**found, "payer_criteria": criteria}
            return card_guard(one)

    @app.post("/v1/recovery/cards", status_code=201)
    def new_card(body: CardIn, request: Request, user: User = Depends(require_role("operator"))):
        """An organization's own card (or, from Teriaq's organization, a shared one), as a first draft."""
        shared = owner_console(request, user)
        if not shared:
            physician_desk(request, user)
        from rcm.db.world_models import CriteriaCard

        with request.app.state.sessions() as db:
            tenant = None if shared else user.tenant_id
            if db.scalar(select(CriteriaCard.id).where(CriteriaCard.key == body.key, CriteriaCard.tenant_id == tenant
                                                       if tenant else CriteriaCard.tenant_id.is_(None))):
                raise ApiError(409, "exists", "A card with this key exists")

            def make() -> dict[str, Any]:
                card = CriteriaCard(tenant_id=tenant, key=body.key, title_en=body.title_en, title_ar=body.title_ar,
                                    match={"all": body.words, **({"kinds": body.kinds} if body.kinds else {})},
                                    created_by=user.user_id)
                db.add(card)
                db.flush()
                v = cards.new_version(db, card, _version_body(body), user.user_id)
                db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="criteria_card_created",
                                object_type="criteria_card", object_id=body.key))
                db.commit()
                return {"key": card.key, "version": v.number, "status": v.status}
            return card_guard(make)

    @app.post("/v1/recovery/cards/{key}/versions", status_code=201)
    def new_card_version(key: str, body: VersionIn, request: Request, user: User = Depends(require_role("operator"))):
        with request.app.state.sessions() as db:
            def make() -> dict[str, Any]:
                card = cards.card_row(db, user.tenant_id, key)
                editable(request, user, card)
                v = cards.new_version(db, card, _version_body(body), user.user_id)
                db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="criteria_card_drafted",
                                object_type="criteria_card", object_id=key, detail={"version": v.number}))
                db.commit()
                return {"key": key, "version": v.number, "status": v.status}
            return card_guard(make)

    @app.post("/v1/recovery/cards/{key}/versions/{number}/{action}")
    def card_lifecycle(key: str, number: int, action: Literal["approve", "activate"], request: Request,
                       body: ApproveCardIn | None = None, user: User = Depends(require_role("operator"))):
        """A clinician approves a draft (named, with its sources), then it is activated: only an active card is the
        standard a paper is read against."""
        with request.app.state.sessions() as db:
            def run() -> dict[str, Any]:
                card = cards.card_row(db, user.tenant_id, key)
                editable(request, user, card)
                if action == "approve":
                    if body is None:
                        raise cards.CardError("the reviewing clinician's name is required")
                    v = cards.approve(db, card, number, user.user_id, body.reviewer)
                else:
                    v = cards.activate(db, card, number)
                db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action=f"criteria_card_{action}d",
                                object_type="criteria_card", object_id=key, detail={"version": number}))
                db.commit()
                return {"key": key, "version": v.number, "status": v.status}
            return card_guard(run)

    @app.post("/v1/recovery/cards/{key}/payer-criteria", status_code=201)
    def add_payer_criterion(key: str, body: PayerCriterionIn, request: Request,
                            user: User = Depends(require_role("operator"))):
        """A payer's own condition on a card, from what the payer wrote, with that source (C36)."""
        codes = [c.strip().upper() for c in body.codes if c.strip()]
        if body.kind == "diagnosis" and not codes:
            raise ApiError(422, "invalid_request", "A diagnosis condition lists its ICD-10-AM codes")
        with request.app.state.sessions() as db:
            if key != "generic":
                card_guard(lambda: cards.card_row(db, user.tenant_id, key))
            row = PayerCriterion(tenant_id=user.tenant_id, card_key=key, payer=body.payer.strip(), kind=body.kind,
                                 text=body.text.strip(), codes=codes, source=body.source.strip(), created_by=user.user_id)
            db.add(row)
            db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="payer_criterion_added",
                            object_type="criteria_card", object_id=key, detail={"payer": body.payer[:60]}))
            db.commit()
            return {"id": row.id}

    @app.delete("/v1/recovery/payer-criteria/{criterion_id}", status_code=204)
    def remove_payer_criterion(criterion_id: int, request: Request, user: User = Depends(require_role("operator"))):
        with request.app.state.sessions() as db:
            row = db.get(PayerCriterion, criterion_id)
            if row is None or row.tenant_id != user.tenant_id:
                raise ApiError(404, "not_found", "No such condition")
            row.active = False
            db.commit()
        return Response(status_code=204)

    # ---- the validation month (C49): the owner console --------------------------------------------------------------
    @app.get("/v1/owner/tenants/{tenant_id}/pilot")
    def get_pilot(tenant_id: str, request: Request, user: User = Depends(require_owner)):
        with request.app.state.sessions() as db:
            row = db.get(Tenant, tenant_id)
            if row is None:
                raise ApiError(404, "not_found", "No such organization")
            claims = origins(db, tenant_id)
            return json_safe({"pilot": (row.config_json or {}).get("pilot"), "has_uploads": "uploaded" in claims})

    @app.put("/v1/owner/tenants/{tenant_id}/pilot")
    def set_pilot(tenant_id: str, body: PilotIn, request: Request, user: User = Depends(require_owner)):
        with request.app.state.sessions() as db:
            pilot = guard(lambda: desk.set_pilot(db, tenant_id, body.payers, body.starts_on, body.ends_on))
            db.add(AuditLog(tenant_id=tenant_id, user_id=f"teriaq:{user.user_id}", action="pilot_set",
                            object_type="tenant", object_id=tenant_id, detail={"payers": len(body.payers)}))
            db.commit()
            return pilot

    @app.delete("/v1/owner/tenants/{tenant_id}/pilot", status_code=204)
    def end_pilot(tenant_id: str, request: Request, user: User = Depends(require_owner)):
        with request.app.state.sessions() as db:
            if db.get(Tenant, tenant_id) is None:
                raise ApiError(404, "not_found", "No such organization")
            desk.end_pilot(db, tenant_id)
            db.add(AuditLog(tenant_id=tenant_id, user_id=f"teriaq:{user.user_id}", action="pilot_ended",
                            object_type="tenant", object_id=tenant_id))
            db.commit()
        return Response(status_code=204)

    @app.post("/v1/owner/tenants/{tenant_id}/pilot/purge")
    async def purge_pilot(tenant_id: str, body: PurgeIn, request: Request, user: User = Depends(require_owner)):
        """Everything the organization uploaded for Denial Recovery, deleted (the agreement's promise when a
        validation month ends without a subscription). The organization's id must be typed to confirm."""
        if body.confirm != tenant_id:
            raise ApiError(422, "confirm", "Type the organization's id to confirm the deletion")
        with request.app.state.sessions() as db:
            if db.get(Tenant, tenant_id) is None:
                raise ApiError(404, "not_found", "No such organization")
            if is_sandbox(db, tenant_id):
                raise ApiError(409, "sandbox_tenant", "A demonstration organization is reset, not purged")
        counts = await run_in_threadpool(lambda: guard(lambda: desk.purge(
            request.app.state.sessions, tenant_id, request.app.state.settings.data_dir, f"teriaq:{user.user_id}")))
        return {"deleted": counts}


def _version_body(body: VersionIn) -> dict[str, Any]:
    return {"criteria": [c.model_dump() for c in body.criteria], "groups": body.groups,
            "sources": [{**s.model_dump(), "read_on": s.read_on.isoformat() if s.read_on else None} for s in body.sources],
            "note_en": body.note_en or "", "note_ar": body.note_ar or ""}
