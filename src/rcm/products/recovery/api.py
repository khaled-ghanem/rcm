"""Recovery workflow routes: the work queue of denied claims, the agent's packages, human review and payer answers, and
the two-stage intake (docs/services/recovery.md): every denied line sorted into ready / one paper / close / review, and
the one paper a line needs read when a person uploads it.

Reading needs viewer; preparing, reviewing, recording answers and reading a paper need operator (the claims team).
Deciding (approving a package, writing lines off, approving a batch) belongs to the desk of what is decided
(docs/services/recovery.md, C8): the approver decides the specialist's lines, the claims physician the clinical ones.
Nothing is sent to a payer from here: "sent" records that a person sent the approved package.
"""

from __future__ import annotations

import secrets
from collections import OrderedDict
from collections.abc import Callable
from datetime import date
from typing import Any, Literal
from urllib.parse import quote

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm.exc import StaleDataError
from starlette.concurrency import run_in_threadpool

from rcm.admin import branches
from rcm.api.plan_routes import four_eyes_on
from rcm.batch import storage
from rcm.db.crypto import MissingKey
from rcm.db.models import AuditLog, UserAccount
from rcm.db.world_models import ApprovalLink
from rcm.jsonutil import json_safe
from rcm.logging import get_logger
from rcm.platform.clinical_text import bind
from rcm.platform.errors import ApiError
from rcm.platform.identity import User, require_role
from rcm.platform.sandbox import is_sandbox
from rcm.recovery_agent import (
    backtest,
    benefits,
    bulk,
    chat,
    desk,
    extract,
    needs,
    outcomes,
    pdfout,
    priority,
    settlement,
    style,
    triage,
    workflow,
)
from rcm.recovery_agent.evaluation import bench
from rcm.recovery_agent.service import (
    FourEyes,
    NotFound,
    RecoveryError,
    RecoveryService,
    ReplyBlocked,
    WrongDesk,
)
from rcm.subscriptions.access import desks_of
from rcm.world import kb

VIEWS = Literal["ready", "document", "writeoff", "patient", "review", "done", "escalation"]

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_PASTED = 100_000  # characters of a pasted paper
BULK_JOBS = 50  # drops kept in memory for their results (per process)
log = get_logger(__name__)
MAX_SHEET = 10_000_000  # a filled approvals sheet
MAX_BACKTEST = 50_000_000  # a month's denial sheet


class CorrectionReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_seq: int = Field(ge=1)
    source_reference: str = Field(min_length=3, max_length=200)
    change: str = Field(min_length=10, max_length=2000)
    confirmed: Literal[True]


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int | None = Field(default=None, ge=1)
    note: str | None = Field(default=None, max_length=1000)
    letter_en: str | None = Field(default=None, max_length=50_000)
    letter_ar: str | None = Field(default=None, max_length=50_000)
    sent_on: date | None = None
    correction_reviews: list[CorrectionReviewIn] = Field(default_factory=list, max_length=1000)


class AnswerItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    item_seq: int = Field(ge=1)
    outcome: Literal["approved", "partial", "denied"]
    approved_amount: float = Field(default=0.0, ge=0)
    approved_qty: float | None = Field(default=None, ge=0)
    reason_codes: list[str] = Field(default_factory=list, max_length=10)
    remark: str | None = Field(default=None, max_length=2000)
    info_request: str | None = Field(default=None, max_length=2000)


class LineRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim_ref: str = Field(min_length=1, max_length=64)
    item_seq: int = Field(ge=1)


class LineFilters(BaseModel):
    """The lines a batch acts on when no list is given: every line the person's view shows with these filters."""

    model_config = ConfigDict(extra="forbid")
    queue: Literal["specialist", "physician"] | None = None
    view: VIEWS | None = None
    payer: str | None = Field(default=None, max_length=200)
    q: str | None = Field(default=None, max_length=200)
    small: bool | None = None
    mine: bool = False


class LinesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lines: list[LineRef] | None = Field(default=None, max_length=5000)
    filters: LineFilters = Field(default_factory=LineFilters)
    reason: str | None = Field(default=None, min_length=5, max_length=2000)


class ApprovalIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pa_ref: str = Field(min_length=1, max_length=64)


class PriceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    service_code: str = Field(min_length=1, max_length=64)
    price: float = Field(gt=0, le=10_000_000)
    service_name: str | None = Field(default=None, max_length=300)


class PricesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payer: str = Field(min_length=1, max_length=200)
    effective_from: date | None = None
    prices: list[PriceIn] = Field(min_length=1, max_length=500)


class PayersIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payers: list[str] | None = Field(default=None, max_length=100)


class DepartmentsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    departments: list[str] | None = Field(default=None, max_length=100)


class AnswerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decided_on: date
    received_on: date | None = None
    items: list[AnswerItemIn] = Field(min_length=1, max_length=500)


class CommitteeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim_ref: str = Field(min_length=1, max_length=64)
    item_seq: int = Field(ge=1)
    outcome: Literal["agreed_paid", "agreed_closed", "to_chi"]
    met_on: date
    amount: float | None = Field(default=None, ge=0)


class SettlementApproveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payer: str = Field(min_length=1, max_length=100)


class PatternIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payer: str = Field(min_length=1, max_length=100)
    reason_code: str = Field(min_length=1, max_length=20)


class WorkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim_ref: str = Field(min_length=1, max_length=64)
    item_seq: int | None = Field(default=None, ge=1)


class ChatIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=1000)


class StyleIn(BaseModel):
    """The organization's style guide (backlog 16): fixed words, and phrases whose lines are left out."""

    model_config = ConfigDict(extra="forbid")
    salutation_en: str = Field(default="", max_length=400)
    salutation_ar: str = Field(default="", max_length=400)
    closing_en: str = Field(default="", max_length=400)
    closing_ar: str = Field(default="", max_length=400)
    drop: list[str] = Field(default_factory=list, max_length=50)
    payers: dict[str, dict[str, list[str]]] = Field(default_factory=dict)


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
        except WrongDesk as exc:  # the other desk decides it (C8)
            raise ApiError(403, "desk_role", str(exc)) from exc
        except ReplyBlocked as exc:
            raise ApiError(409, "reply_blocked", str(exc)) from exc
        except RecoveryError as exc:
            raise ApiError(409, "recovery_state", str(exc)) from exc
        except StaleDataError as exc:
            raise ApiError(409, "recovery_state", "This reply changed during your review. Reload and review it again.") from exc
        except MissingKey as exc:
            raise ApiError(503, "data_key", str(exc)) from exc

    # ---- the two-stage intake -----------------------------------------------------------------------------------
    def triage_service(request: Request) -> triage.TriageService:
        return request.app.state.triage

    def triage_lines(request: Request, user: User, site: int | None, *, refresh: bool = False) -> list[dict]:
        """Every denied line in reach, its doctor question as it stands this hour; in a validation month (C49) only
        the month's payers."""
        sites = branches.narrow(branches.scope_of(request, user, ("recovery",)), site)
        try:
            lines = triage_service(request).items(user.tenant_id, sites, refresh=refresh)
        except MissingKey as exc:
            raise ApiError(503, "data_key", str(exc)) from exc
        with request.app.state.sessions() as db:
            pilot = triage.recovery_settings(db, user.tenant_id).get("pilot") or {}
        if pilot.get("payers"):
            lines = [x for x in lines if x["payer"] in pilot["payers"]]
        return desk.with_queries(lines)

    def my_desk(request: Request, user: User) -> tuple[list[str] | None, list[str] | None]:
        """The payers and departments this person works (their desk), each None for all."""
        with request.app.state.sessions() as db:
            row = db.scalar(select(UserAccount).where(UserAccount.username == user.user_id,
                                                      UserAccount.tenant_id == user.tenant_id))
            if row is None:
                return None, None
            return (list(row.payers) if row.payers else None), (list(row.departments) if row.departments else None)

    def my_payers(request: Request, user: User) -> list[str] | None:
        return my_desk(request, user)[0]

    def matching(lines: list[dict], bucket: str | None, payer: str | None, owner: str | None, q: str | None,
                 queue: str | None = None, view: str | None = None, small: bool | None = None,
                 payers: list[str] | None = None, departments: list[str] | None = None) -> list[dict]:
        needle = (q or "").strip().upper()
        if view == "escalation":  # the clinical lines due soonest or waiting on a doctor (C41), in that order
            lines, view, queue = desk.escalation(lines), None, queue or triage.PHYSICIAN
        return [x for x in lines if not x.get("in_followup") and (bucket is None or x["bucket"] == bucket) and (payer is None or x["payer"] == payer)
                and (owner is None or x["owner"] == owner) and (queue is None or x["queue"] == queue)
                and (view is None or triage.view_of(x) == view) and (small is None or x["small"] == small)
                and (payers is None or x["payer"] in payers)
                and (departments is None or (x.get("department") or "") in departments)
                and (not needle or needle in f"{x['claim_ref']} {x['service_code']} {x['service_name']} {x['code'] or ''}"
                     .upper())]

    def chosen(request: Request, user: User, body: LinesIn, site: int | None) -> list[dict]:
        """The triage rows a batch acts on: the listed lines (only those in reach), else all that match the filters."""
        lines = triage_lines(request, user, site, refresh=True)
        f = body.filters
        if body.lines is not None:
            wanted = {(x.claim_ref, x.item_seq) for x in body.lines}
            return [x for x in lines if (x["claim_ref"], x["item_seq"]) in wanted]
        payers, departments = my_desk(request, user) if f.mine else (None, None)
        return matching(lines, None, f.payer, None, f.q, f.queue, f.view, f.small, payers, departments)

    def decided_by(request: Request, user: User, rows: list[dict]) -> list[dict]:
        """The rows of the desks this person decides (C8): the others are left, counted as skipped."""
        mine = desks_of(request.app.state.sessions, user)
        return [x for x in rows if x["queue"] in mine]

    @app.get("/v1/recovery/triage")
    def recovery_triage(request: Request, bucket: Literal["ready", "document", "close", "review"] | None = None,
                        payer: str | None = None, owner: str | None = None, q: str | None = None, limit: int = 50,
                        offset: int = 0, site: int | None = None,
                        queue: Literal["specialist", "physician"] | None = None, view: VIEWS | None = None,
                        small: bool | None = None, mine: bool = False,
                        sort: Literal["priority", "expected", "amount", "deadline", "payer", "code", "claim"] = "priority",
                        order: Literal["asc", "desc"] | None = None, user: User = Depends(require_role("viewer"))):
        """Every denied line sorted the way a denial specialist sorts it (stage 1): `summary` counts every line of
        the branches in reach (per queue and view, and the physician's escalation bar), `lines` / `total` the ones
        matching the filters, in the chosen order (by default the most money likely recovered today; the escalation
        bar by time left). `mine` keeps the person's own payers and departments; `desks` are the desks they decide."""
        lines = triage_lines(request, user, site)
        payers, departments = my_desk(request, user)
        rows = matching(lines, bucket, payer, owner, q, queue, view, small, payers if mine else None,
                        departments if mine else None)
        if view != "escalation":
            rows = priority.order(rows, sort, None if order is None else order == "desc")
        with request.app.state.sessions() as db:
            synthetic = is_sandbox(db, user.tenant_id)
            settings = triage.recovery_settings(db, user.tenant_id)
            money = outcomes.money(db, user.tenant_id, lines)
        active_lines = [x for x in lines if not x.get("in_followup")]
        summary = triage.summarize(active_lines)
        summary["followup_items"] = len(lines) - len(active_lines)
        summary["papers"] = {q: {"items": sum(x["bucket"] == "document" and x["queue"] == q and not x.get("state") for x in active_lines),
                                 "claims": len({x["claim_ref"] for x in active_lines
                                                if x["bucket"] == "document" and x["queue"] == q and not x.get("state")})}
                             for q in ("specialist", "physician")}
        due = desk.escalation(active_lines)
        summary["escalation"] = {  # beside the views (a line in it is also in "ready" or "document")
            "items": len(due), "at_stake": round(sum(x["at_stake"] for x in due), 2),
            "expected": round(sum(x.get("expected", 0.0) for x in due), 2),
            "overdue": sum(1 for x in due if (x.get("query") or {}).get("overdue"))}
        start = max(0, offset)
        return json_safe({"summary": {**summary, "money": money},
                          "lines": rows[start:start + max(1, min(limit, 500))],
                          "total": len(rows), "payers": sorted({x["payer"] for x in lines}),
                          "departments": sorted({x["department"] for x in lines if x.get("department")}),
                          "synthetic": synthetic, "my_payers": payers, "my_departments": departments,
                          "desks": sorted(desks_of(request.app.state.sessions, user)), "settings": settings})

    @app.get("/v1/recovery/triage.xlsx")
    def recovery_triage_workbook(request: Request, lang: Literal["en", "ar"] = "en",
                                 bucket: Literal["ready", "document", "close", "review"] | None = None,
                                 payer: str | None = None, owner: str | None = None, q: str | None = None,
                                 site: int | None = None, queue: Literal["specialist", "physician"] | None = None,
                                 view: VIEWS | None = None, small: bool | None = None, mine: bool = False,
                                 sort: Literal["priority", "expected", "amount", "deadline", "payer", "code",
                                               "claim"] = "priority",
                                 order: Literal["asc", "desc"] | None = None, user: User = Depends(require_role("viewer"))):
        """The triage as a workbook, in the order the screen shows: the lines, then the justifications and the
        doctors' queries."""
        payers, departments = my_desk(request, user) if mine else (None, None)
        rows = matching(triage_lines(request, user, site), bucket, payer, owner, q, queue, view, small, payers,
                        departments)
        if view != "escalation":
            rows = priority.order(rows, sort, None if order is None else order == "desc")
        name = "فرز_المرفوضات.xlsx" if lang == "ar" else "denial_triage.xlsx"
        quoted = quote(name)
        disposition = f"attachment; filename*=utf-8''{quoted}" if quoted != name else f'attachment; filename="{name}"'
        return Response(triage.export(rows, lang), media_type=XLSX_TYPE, headers={"Content-Disposition": disposition})

    @app.post("/v1/recovery/lines/{action}")
    def decide_lines(action: Literal["writeoff", "patient", "reopen", "valid"], body: LinesIn, request: Request,
                     site: int | None = None, user: User = Depends(require_role("operator"))):
        """The write-off basket approved (`writeoff`), lines sent to patient accounts (`patient`), a decision undone
        (`reopen`), or the claims physician's verdict that a clinical denial is right (`valid`, C34): only lines that
        sit in that view, of a desk this person decides, act; the others are counted as skipped."""
        rows = chosen(request, user, body, site)
        if action == "valid":
            fit = [x for x in rows if x["queue"] == triage.PHYSICIAN and triage.view_of(x) in ("ready", "document")]
            fit = [{**x, "summary_en": f"The claims physician confirmed the denial is right. {x.get('summary_en') or ''}"}
                   for x in fit]
        else:
            want = {"writeoff": "writeoff", "patient": "patient", "reopen": "done"}[action]
            review_rows = [x for x in rows if triage.view_of(x) == "review"] if action in ("writeoff", "patient") else []
            if review_rows and (not body.reason or len(body.reason.strip()) < 5):
                raise ApiError(422, "validation_error", "A documented reason is required for a manual review decision")
            fit = [x for x in rows if triage.view_of(x) == want] + review_rows
        fit = decided_by(request, user, fit)
        if body.reason:
            fit = [{**x, "summary_en": body.reason.strip()} for x in fit]
        state = {"writeoff": triage.WRITTEN_OFF, "patient": triage.PATIENT_COLLECTION, "reopen": None,
                 "valid": triage.WRITTEN_OFF}[action]
        out = guarded(lambda: service(request).decide_lines(user.tenant_id, fit, state, user.user_id))
        return {**out, "skipped": out["skipped"] + len(rows) - len(fit)}

    @app.post("/v1/recovery/batch/{action}")
    def batch(action: Literal["prepare", "approve"], body: LinesIn, request: Request, site: int | None = None,
              user: User = Depends(require_role("operator"))):
        """Many ready lines at once (the small lines, the corrections): `prepare` makes a draft package for each of
        their claims that has none; `approve` approves those drafts (the deciding desk's call, C8; with four eyes on, a
        person never approves what they prepared)."""
        rows = [x for x in chosen(request, user, body, site) if triage.view_of(x) == "ready"]
        refs = list(dict.fromkeys(x["claim_ref"] for x in rows))[:500]
        if action == "prepare":
            return guarded(lambda: service(request).prepare_many(user.tenant_id, refs, user.user_id))
        with request.app.state.sessions() as db:
            four_eyes = four_eyes_on(db, user.tenant_id)
        mine = desks_of(request.app.state.sessions, user)
        return guarded(lambda: service(request).approve_many(user.tenant_id, refs, user.user_id, four_eyes, mine))

    @app.post("/v1/recovery/patterns/act")
    def act_on_pattern(body: PatternIn, request: Request, site: int | None = None,
                       user: User = Depends(require_role("operator"))):
        """A pattern turned into one action (C54): the same payer and reason across claims; every ready line of it gets
        its draft package in one go (each still approved by a person)."""
        sites = branches.narrow(branches.scope_of(request, user, ("recovery",)), site)
        rows = [x for x in triage_service(request).items(user.tenant_id, sites)
                if x["payer"] == body.payer and x.get("code") == body.reason_code and triage.view_of(x) == "ready"]
        refs = list(dict.fromkeys(x["claim_ref"] for x in rows))[:500]
        if not refs:
            raise ApiError(404, "not_found", "No ready line of this payer and reason")
        made = guarded(lambda: service(request).prepare_many(user.tenant_id, refs, user.user_id))
        return {**made, "lines": len(rows), "claims": len(refs)}

    @app.get("/v1/recovery/executive")
    def executive_page(request: Request, lang: Literal["en", "ar"] = "ar", user: User = Depends(require_role("viewer"))):
        """One page for the finance director (C52): what was denied, what is recoverable, what came back, where
        denials start, and the team's time, from the scorecard and the prevention report. A printable page."""
        sites = branches.scope_of(request, user, ("recovery",))
        rows = triage_service(request).items(user.tenant_id, sites)
        with request.app.state.sessions() as db:
            score = desk.scorecard(db, user.tenant_id)
        return {"html": desk.executive(score, desk.prevention(rows, "team"), triage.summarize(rows), lang)}

    @app.post("/v1/recovery/claims/{claim_ref}/items/{seq}/approval")
    def confirm_approval(claim_ref: str, seq: int, body: ApprovalIn, request: Request,
                         user: User = Depends(require_role("operator"))):
        """A person confirms that the approval the agent found near the service date is this line's (C7); only the
        candidate the agent offered can be confirmed. The line is then answered with it."""
        branches.guard_claim(request, user, claim_ref, ("recovery",))
        svc = triage_service(request)
        try:
            _tools, _case, _denied, row = svc.one(user.tenant_id, claim_ref, seq)
        except triage.NotDenied as exc:
            raise ApiError(404, "not_found", "No denied line with this claim and item") from exc
        candidate = row.get("candidate") or {}
        if candidate.get("pa_ref") != body.pa_ref:
            raise ApiError(409, "not_a_candidate", "This approval is not the one found for this line")
        with request.app.state.sessions() as db:
            db.add(ApprovalLink(tenant_id=user.tenant_id, claim_ref=claim_ref, item_seq=seq, pa_ref=body.pa_ref,
                                created_by=user.user_id))
            db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="approval_confirmed",
                            object_type="claim", object_id=claim_ref, detail={"item": seq}))
            db.commit()
        _tools, _case, _denied, row = svc.one(user.tenant_id, claim_ref, seq)
        return json_safe(row)

    # ---- what the team needs from other departments (C39) ----------------------------------------------------------
    @app.get("/v1/recovery/needs")
    def recovery_needs(request: Request, site: int | None = None, user: User = Depends(require_role("viewer"))):
        """At most three packets (approvals desk, prices, medical records), largest money first."""
        return json_safe({"packets": needs.packets(triage_lines(request, user, site))})

    def workbook(content: bytes, name_en: str, name_ar: str, lang: str) -> Response:
        name = name_ar if lang == "ar" else name_en
        quoted = quote(name)
        disposition = f"attachment; filename*=utf-8''{quoted}" if quoted != name else f'attachment; filename="{name}"'
        return Response(content, media_type=XLSX_TYPE, headers={"Content-Disposition": disposition})

    @app.get("/v1/recovery/needs/approvals.xlsx")
    def approvals_fill_sheet(request: Request, payer: str | None = None, lang: Literal["en", "ar"] = "en",
                             site: int | None = None, user: User = Depends(require_role("viewer"))):
        """The approvals desk's sheet: the lines that need an approval number, the number and its dates left empty."""
        lines = triage_lines(request, user, site)
        return workbook(needs.fill_sheet(request.app.state.sessions, user.tenant_id, lines, payer),
                        "approvals_to_fill.xlsx", "موافقات_للتعبئة.xlsx", lang)

    @app.post("/v1/recovery/needs/approvals", status_code=201)
    async def load_approvals(request: Request, file: UploadFile = File(...), site: int | None = None,
                             user: User = Depends(require_role("operator"))):
        """The filled sheet back: each approval number becomes that line's approval (member, payer, service)."""
        content = await file.read(MAX_SHEET + 1)
        if len(content) > MAX_SHEET:
            raise ApiError(413, "payload_too_large", "The file is larger than 10 MB")
        lines = triage_lines(request, user, site)

        def run() -> dict:
            try:
                return needs.load_fill_sheet(request.app.state.sessions, user.tenant_id, user.user_id, content,
                                             file.filename or "", lines)
            except kb.SandboxConflict as exc:
                raise ApiError(409, "sandbox_tenant", str(exc)) from exc
            except kb.KbError as exc:
                raise ApiError(422, "invalid_upload", str(exc)) from exc

        return await run_in_threadpool(run)

    @app.get("/v1/recovery/needs/records.xlsx")
    def records_pull_list(request: Request, lang: Literal["en", "ar"] = "en", site: int | None = None,
                          user: User = Depends(require_role("viewer"))):
        """The medical records office's pull list: per record number, which paper of which visit."""
        lines = triage_lines(request, user, site)
        try:
            content = needs.pull_list(request.app.state.sessions, user.tenant_id, lines)
        except MissingKey as exc:
            raise ApiError(503, "data_key", str(exc)) from exc
        return workbook(content, "records_pull_list.xlsx", "قائمة_سحب_الملفات.xlsx", lang)

    @app.post("/v1/recovery/needs/prices", status_code=201)
    def enter_prices(body: PricesIn, request: Request, site: int | None = None,
                     user: User = Depends(require_role("operator"))):
        """The agreed prices of the denied services only (not the contract), typed by the hospital."""
        lines = [x for x in needs.price_lines(triage_lines(request, user, site)) if x["payer"] == body.payer]
        start = body.effective_from or (min(x["service_date"] for x in lines) if lines else date.today())
        try:
            return needs.add_prices(request.app.state.sessions, user.tenant_id, user.user_id, body.payer,
                                    [p.model_dump() for p in body.prices], start)
        except kb.SandboxConflict as exc:
            raise ApiError(409, "sandbox_tenant", str(exc)) from exc
        except kb.KbError as exc:
            raise ApiError(422, "invalid_request", str(exc)) from exc

    @app.get("/v1/recovery/settlement.xlsx")
    def settlement_file(request: Request, payer: str | None = None, lang: Literal["en", "ar"] = "en",
                        user: User = Depends(require_role("viewer"))):
        """Per payer, the lines whose last appeal the payer did not pay, with their history: for the joint reconciliation
        meeting and then the CHI Conciliation and Settlement Center (C24). Downloading it is recorded."""
        with request.app.state.sessions() as db:
            rows = outcomes.settlement_rows(db, user.tenant_id, payer)
            db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="settlement_file",
                            object_type="recovery", object_id=payer or "all", detail={"lines": len(rows)}))
            db.commit()
        return workbook(outcomes.settlement_book(rows, lang), "settlement_file.xlsx", "ملف_التسوية.xlsx", lang)

    # ---- the settlement dossier: the joint committee and the finance approval (C24) ----------------------------------
    def settlement_lines(db, tenant: str, payer: str | None = None) -> list[dict[str, Any]]:
        return settlement.for_center(settlement.with_committee(outcomes.settlement_rows(db, tenant, payer),
                                                               settlement.committee(db, tenant)))

    def settlement_guard(call):
        try:
            return json_safe(call())
        except settlement.SettlementError as exc:
            raise ApiError(404 if exc.code == "not_found" else 422, exc.code, str(exc)) from exc

    @app.get("/v1/recovery/settlement")
    def settlement_view(request: Request, user: User = Depends(require_role("viewer"))):
        """Per payer what is still denied after the appeals (what the committee did not settle), with each line's
        committee outcome and whether the payer's dossier is approved for sending."""
        with request.app.state.sessions() as db:
            every = settlement.with_committee(outcomes.settlement_rows(db, user.tenant_id),
                                              settlement.committee(db, user.tenant_id))
            open_ = settlement.for_center(every)
            approved = settlement.approvals(db, user.tenant_id)
        payers = sorted({r["payer"] for r in every})
        return json_safe({"lines": every, "payers": [
            {"payer": p, "lines": sum(1 for r in open_ if r["payer"] == p),
             "amount": round(sum(float(r["amount"]) for r in open_ if r["payer"] == p), 2),
             "approved": settlement.is_approved(approved.get(p), [r for r in open_ if r["payer"] == p]),
             "approval": approved.get(p)} for p in payers]})

    @app.post("/v1/recovery/settlement/committee")
    def settlement_committee(body: CommitteeIn, request: Request, user: User = Depends(require_role("operator"))):
        """What the joint reconciliation committee agreed for one line."""
        branches.guard_claim(request, user, body.claim_ref, ("recovery",))
        with request.app.state.sessions() as db:
            return settlement_guard(lambda: settlement.record_committee(
                db, user.tenant_id, body.claim_ref, body.item_seq, body.outcome, body.met_on, body.amount, user.user_id))

    @app.post("/v1/recovery/settlement/approve")
    def settlement_approve(body: SettlementApproveIn, request: Request, user: User = Depends(require_role("operator"))):
        """The organization's administrator or a recovery approver (finance) approves one payer's dossier as it is."""
        if user.role != "admin" and "specialist" not in desks_of(request.app.state.sessions, user):
            raise ApiError(403, "desk_role", "A settlement dossier is approved by the administrator or a recovery approver")
        with request.app.state.sessions() as db:
            lines = settlement_lines(db, user.tenant_id, body.payer)
            return settlement_guard(lambda: settlement.approve(db, user.tenant_id, body.payer, lines, user.user_id))

    @app.get("/v1/recovery/settlement/dossier")
    def settlement_dossier(request: Request, payer: str | None = None, lang: Literal["en", "ar"] = "ar",
                           user: User = Depends(require_role("viewer"))):
        """The dossier as a printable page (the browser prints it to PDF); a payer not approved prints as a draft."""
        with request.app.state.sessions() as db:
            lines = settlement_lines(db, user.tenant_id, payer)
            approved = settlement.approvals(db, user.tenant_id)
            db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="settlement_dossier",
                            object_type="recovery", object_id=payer or "all", detail={"lines": len(lines)}))
            db.commit()
        return {"html": settlement.dossier(lines, approved, lang, payer), "lines": len(lines)}

    # ---- coverage: tables of benefits and the registration card (C20, C6) --------------------------------------------
    @app.post("/v1/recovery/work/opened", status_code=204)
    def work_opened(body: WorkIn, request: Request, user: User = Depends(require_role("viewer"))):
        """A person opened a line (staff time, C47): the time and the line only."""
        branches.guard_claim(request, user, body.claim_ref, ("recovery",))
        with request.app.state.sessions() as db:
            desk.record_work(db, user.tenant_id, user.user_id, "opened", body.claim_ref, body.item_seq)
        return Response(status_code=204)

    @app.get("/v1/recovery/benefits")
    def benefit_tables(request: Request, user: User = Depends(require_role("viewer"))):
        """The tables of benefits on file, and the payers whose limit denials are worth asking for theirs."""
        sites = branches.scope_of(request, user, ("recovery",))
        lines = triage_service(request).items(user.tenant_id, sites)
        with request.app.state.sessions() as db:
            on_file = benefits.tables(db, user.tenant_id)
        return json_safe({"tables": on_file, "needed": benefits.needed(lines, on_file)})

    @app.post("/v1/recovery/benefits", status_code=201)
    async def benefit_upload(request: Request, payer: str = Form(..., max_length=100),
                             policy_class: str = Form(default="all", max_length=64), file: UploadFile = File(...),
                             user: User = Depends(require_role("operator"))):
        from rcm.claims.ingest import read_table

        content = await file.read(extract.MAX_BYTES + 1)
        try:
            rows = benefits.parse(read_table(content, file.filename or "table.csv"))
        except benefits.BenefitError as exc:
            raise ApiError(422, "invalid_upload", str(exc), [{"ar": exc.ar}]) from exc
        except Exception as exc:  # an unreadable sheet: the reader's own errors
            raise ApiError(422, "invalid_upload", "The table could not be read", [{"ar": "تعذّرت قراءة الجدول"}]) from exc
        with request.app.state.sessions() as db:
            return benefits.save(db, user.tenant_id, payer, policy_class, rows, file.filename or "", user.user_id)

    @app.get("/v1/recovery/eligibility-card")
    def eligibility_card(request: Request, lang: Literal["en", "ar"] = "ar", user: User = Depends(require_role("viewer"))):
        """The front desk's registration card: the eligibility reasons per payer and what to check (aggregates only)."""
        sites = branches.scope_of(request, user, ("recovery",))
        cells = benefits.eligibility(triage_service(request).items(user.tenant_id, sites))
        return {"html": benefits.card(cells, lang), "reasons": len(cells)}

    @app.post("/v1/recovery/backtest")
    async def recovery_backtest(request: Request, claims: UploadFile = File(...), settlement: UploadFile = File(...),
                                approvals: UploadFile | None = File(default=None),
                                date_order: Literal["DMY", "MDY"] | None = Form(default=None),
                                baseline: bool = Form(default=False),
                                lang: Literal["en", "ar"] = "en", user: User = Depends(require_role("operator"))):
        """A closed month run through the triage blind, beside what the team got back (C46): the workbook of what was
        actionable. Everything is read in memory and nothing is stored, except, when an administrator asks
        (`baseline`), the month's totals as the validation month's baseline (C47: no line, no claim)."""
        if baseline and user.role != "admin":
            raise ApiError(403, "forbidden", "Only an administrator saves the baseline")
        files: list[tuple[bytes, str] | None] = []
        for f in (claims, settlement, approvals):
            if f is None:
                files.append(None)
                continue
            content = await f.read(MAX_BACKTEST + 1)
            if len(content) > MAX_BACKTEST:
                raise ApiError(413, "payload_too_large", "A file is larger than 50 MB")
            files.append((content, f.filename or ""))
        with request.app.state.sessions() as db:
            small = float(triage.recovery_settings(db, user.tenant_id)["small_sar"])

        def run() -> bytes:
            try:
                claims_file, settlement_file_ = files[0], files[1]
                assert claims_file is not None and settlement_file_ is not None  # both are required uploads
                result = backtest.run(claims_file, settlement_file_, files[2], date_order, small)
            except backtest.BacktestError as exc:
                raise ApiError(422, "invalid_upload", str(exc)) from exc
            if baseline:
                with request.app.state.sessions() as db:
                    desk.save_baseline(db, user.tenant_id, result, user.user_id)
                    db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="pilot_baseline_saved",
                                    object_type="recovery", object_id="backtest", detail={"lines": result["count"]}))
                    db.commit()
            return backtest.workbook(result, lang)

        content = await run_in_threadpool(run)
        return workbook(content, "closed_month_backtest.xlsx", "اختبار_الشهر_المغلق.xlsx", lang)

    @app.get("/v1/me/payers")
    def get_my_payers(request: Request, user: User = Depends(require_role("viewer"))):
        """The payers this person works in Denial Recovery (a payer desk); null = all."""
        return {"payers": my_payers(request, user)}

    @app.put("/v1/me/payers")
    def put_my_payers(body: PayersIn, request: Request, user: User = Depends(require_role("viewer"))):
        with request.app.state.sessions() as db:
            row = db.scalar(select(UserAccount).where(UserAccount.username == user.user_id,
                                                      UserAccount.tenant_id == user.tenant_id))
            if row is None:  # a key or a dev token has no account to keep it on
                raise ApiError(409, "no_account", "Only a signed-in person keeps a list of payers")
            row.payers = sorted({p.strip() for p in body.payers if p.strip()}) if body.payers else None
            db.commit()
            return {"payers": row.payers}

    @app.get("/v1/me/departments")
    def get_my_departments(request: Request, user: User = Depends(require_role("viewer"))):
        """The departments this person works in Denial Recovery (a claims physician's desk, C8); null = all."""
        return {"departments": my_desk(request, user)[1]}

    @app.put("/v1/me/departments")
    def put_my_departments(body: DepartmentsIn, request: Request, user: User = Depends(require_role("viewer"))):
        with request.app.state.sessions() as db:
            row = db.scalar(select(UserAccount).where(UserAccount.username == user.user_id,
                                                      UserAccount.tenant_id == user.tenant_id))
            if row is None:
                raise ApiError(409, "no_account", "Only a signed-in person keeps a list of departments")
            row.departments = (sorted({d.strip()[:200] for d in body.departments if d.strip()})
                               if body.departments else None)
            db.commit()
            return {"departments": row.departments}

    @app.post("/v1/recovery/claims/{claim_ref}/items/{seq}/evaluate")
    async def evaluate_paper(claim_ref: str, seq: int, request: Request, background: BackgroundTasks,
                             file: UploadFile | None = File(default=None),
                             text: str | None = Form(default=None), doc_ref: str | None = Form(default=None),
                             user: User = Depends(require_role("operator"))):
        """Stage 2: the one paper this line needs (an uploaded PDF, Word or text file, pasted text, or `doc_ref`, a
        paper already on file) read against what the agent asked for: enough -> the justification and the NPHIES
        Communication; not enough -> the question to the treating doctor. Kept (encrypted) only for a real
        organization; a clinical reading kept is then read by the clinical reviewer's model in shadow, when the owner
        switched it on (C33, C38)."""
        branches.guard_claim(request, user, claim_ref, ("recovery",))
        sections: list[tuple[str, str]] | None = None  # None with doc_ref: the paper on file is read
        title, content_type = "", "text/plain"
        original: bytes | None = None
        scan: dict | None = None  # how a scanned paper was read (OCR), kept with the reading
        if doc_ref:
            sections = None
        elif file is not None and file.filename:
            content = await file.read(extract.MAX_BYTES + 1)
            try:
                paper = await run_in_threadpool(extract.read, content, file.filename)  # OCR takes seconds
            except extract.Unreadable as exc:
                raise ApiError(422, "unreadable_document", str(exc), [{"ar": exc.ar}]) from exc
            sections, scan = paper.sections, paper.scan
            title, content_type = file.filename[:300], extract.content_type(file.filename)
            original = content
        elif text and text.strip():
            if len(text) > MAX_PASTED:
                raise ApiError(413, "payload_too_large", "The pasted text is longer than 100,000 characters")
            sections, title = [("p1", text.strip())], "pasted text"
        else:
            raise ApiError(422, "invalid_request", "Upload the paper, paste its text, or name a paper on file")
        svc = triage_service(request)

        def run() -> dict:
            try:
                return svc.evaluate(user.tenant_id, claim_ref, seq, user.user_id, sections=sections, title=title,
                                    content_type=content_type, doc_ref=doc_ref or None, original=original,
                                    source={"scan": scan} if scan else None)
            except triage.NotDenied as exc:
                raise ApiError(404, "not_found", "No denied line with this claim and item") from exc
            except triage.NoPaperNeeded as exc:
                raise ApiError(409, "no_paper_needed", "This line does not wait for a paper") from exc
            except MissingKey as exc:
                raise ApiError(503, "data_key", str(exc)) from exc
            except kb.KbError as exc:  # prod without RCM_DATA_KEY: clinical text is never kept in the clear
                raise ApiError(503, "data_key", str(exc)) from exc

        reading = await run_in_threadpool(run)
        if reading.get("stored") and reading.get("review") and svc.reviewer_client is not None:
            background.add_task(svc.shadow_review, user.tenant_id, reading["id"])
        return json_safe(reading)

    # ---- talking to the agent about a package; the organization's style guide (backlog 16) ---------------------------
    def chat_client(request: Request):
        """The model that rewords letters, built once per process (None without one: commands and questions still work)."""
        if not hasattr(request.app.state, "chat_client"):
            from rcm.recovery_agent.factory import model_clients

            reader, writer = model_clients(request.app.state.settings)
            request.app.state.chat_client = writer or reader
        return request.app.state.chat_client

    def chat_guard(call):
        try:
            return json_safe(call())
        except chat.ChatError as exc:
            status = {"not_found": 404, "invalid_request": 422, "unsupported": 422}.get(exc.code, 409)
            raise ApiError(status, exc.code, str(exc)) from exc
        except style.StyleError as exc:
            status = {"not_found": 404, "invalid_style": 422}.get(exc.code, 409)
            raise ApiError(status, exc.code, str(exc)) from exc
        except MissingKey as exc:
            raise ApiError(503, "data_key", str(exc)) from exc

    @app.get("/v1/recovery/packages/{package_id}/chat")
    def package_chat(package_id: int, request: Request, user: User = Depends(require_role("viewer"))):
        with request.app.state.sessions() as db:
            return chat_guard(lambda: {"messages": chat.history(db, user.tenant_id, package_id),
                                       "model": chat_client(request) is not None})

    @app.post("/v1/recovery/packages/{package_id}/chat", status_code=201)
    def package_say(package_id: int, body: ChatIn, request: Request, background: BackgroundTasks,
                    user: User = Depends(require_role("operator"))):
        """A message to the agent: a command or a question is answered at once; a rewording runs in the background
        (poll the chat). Nothing changes until a proposal is applied."""
        client = chat_client(request)
        answer, run = chat_guard(lambda: chat.post(request.app.state.sessions, user.tenant_id, package_id, user.user_id,
                                                   body.text, client is not None))
        if run and client is not None:
            background.add_task(chat.rewrite, request.app.state.sessions, user.tenant_id, answer["id"],
                                bind(client, user.tenant_id))
        return answer

    @app.post("/v1/recovery/chat/{message_id}/{action}")
    def package_chat_decide(message_id: int, action: Literal["apply", "dismiss"], request: Request,
                            user: User = Depends(require_role("operator"))):
        with request.app.state.sessions() as db:
            return chat_guard(lambda: chat.decide(db, user.tenant_id, message_id, user.user_id, action))

    @app.get("/v1/recovery/style")
    def style_guide(request: Request, user: User = Depends(require_role("viewer"))):
        """The organization's style guide (its versions) and what the edited letters suggest adding to it."""
        with request.app.state.sessions() as db:
            return chat_guard(lambda: {"versions": style.versions(db, user.tenant_id),
                                       "suggestions": style.suggestions(db, user.tenant_id)})

    @app.put("/v1/recovery/style")
    def style_draft(body: StyleIn, request: Request, user: User = Depends(require_role("admin"))):
        with request.app.state.sessions() as db:
            return chat_guard(lambda: style.save_draft(db, user.tenant_id, body.model_dump(), user.user_id))

    @app.post("/v1/recovery/style/{number}/activate")
    def style_activate(number: int, request: Request, user: User = Depends(require_role("admin"))):
        with request.app.state.sessions() as db:
            return chat_guard(lambda: style.activate(db, user.tenant_id, number, user.user_id))

    def bulk_jobs(request: Request) -> OrderedDict[str, dict[str, Any]]:
        if not hasattr(request.app.state, "bulk_jobs"):
            request.app.state.bulk_jobs = OrderedDict()
        return request.app.state.bulk_jobs

    @app.post("/v1/recovery/papers/bulk", status_code=202)
    async def drop_papers(request: Request, background: BackgroundTasks, files: list[UploadFile] = File(...),
                          site: int | None = None, user: User = Depends(require_role("operator"))):
        """A folder of papers dropped at once (C10): files or zips, up to 200 papers and 150 MB. Each is matched to the
        line that waits for it and read there when the match is sure; the rest come back for a person to place. The work
        runs in the background (a scan takes seconds): poll the job. The result holds no clinical text."""
        sites = branches.narrow(branches.scope_of(request, user, ("recovery",)), site)
        received: list[tuple[str, bytes]] = []
        total = 0
        for f in files:
            content = await f.read(bulk.MAX_TOTAL + 1)
            total += len(content)
            if total > bulk.MAX_TOTAL:
                raise ApiError(413, "payload_too_large", "Drop at most 150 MB at a time")
            received.append((f.filename or "paper", content))
        try:
            papers = bulk.unpack(received)  # the limits are checked before anything is read
        except bulk.BulkError as exc:
            raise ApiError(422, "invalid_upload", str(exc), [{"ar": exc.ar}]) from exc
        jobs = bulk_jobs(request)
        job = secrets.token_urlsafe(12)
        jobs[job] = {"tenant": user.tenant_id, "user": user.user_id, "status": "running", "papers": len(papers),
                     "results": None, "summary": None}
        while len(jobs) > BULK_JOBS:
            jobs.popitem(last=False)
        svc = triage_service(request)

        def run() -> None:
            try:
                out = svc.read_drop(user.tenant_id, sites, user.user_id, papers)
                jobs[job].update(status="done", **out)
            except Exception as exc:  # the job says it failed; the log carries the type only
                log.error("bulk drop failed: %s", type(exc).__name__)
                jobs[job].update(status="failed")

        background.add_task(run)  # a plain function: Starlette runs it in a worker thread
        return {"job": job, "papers": len(papers), "status": "running"}

    @app.get("/v1/recovery/papers/bulk/{job}")
    def drop_status(job: str, request: Request, user: User = Depends(require_role("viewer"))):
        found = bulk_jobs(request).get(job)
        if found is None or found["tenant"] != user.tenant_id:
            raise ApiError(404, "not_found", "No such drop")
        return json_safe({k: v for k, v in found.items() if k not in ("tenant", "user")})

    @app.get("/v1/recovery/claims/{claim_ref}/items/{seq}/paper")
    def line_paper(claim_ref: str, seq: int, request: Request, user: User = Depends(require_role("viewer"))):
        """The text of the paper the line's kept reading came from, with the sentences it quoted (the claims
        physician's split screen, C34)."""
        branches.guard_claim(request, user, claim_ref, ("recovery",))
        try:
            paper = triage_service(request).paper(user.tenant_id, claim_ref, seq)
        except triage.NotDenied as exc:
            raise ApiError(404, "not_found", "No denied line with this claim and item") from exc
        except MissingKey as exc:
            raise ApiError(503, "data_key", str(exc)) from exc
        if paper is None:
            raise ApiError(404, "not_found", "No paper was kept for this line")
        return json_safe(paper)

    @app.get("/v1/recovery/claims/{claim_ref}/items/{seq}/paper/original")
    def paper_original(claim_ref: str, seq: int, request: Request, user: User = Depends(require_role("viewer"))):
        """The kept paper's own PDF, for the split screen's page view (C34); 404 when the paper was not a PDF or was
        pasted (the text view stays)."""
        branches.guard_claim(request, user, claim_ref, ("recovery",))
        with request.app.state.sessions() as db:
            reading = triage.stored_resolutions(db, user.tenant_id).get((claim_ref, seq))
        if not reading or not reading.get("doc_ref"):
            raise ApiError(404, "not_found", "No paper was kept for this line")
        path = triage.paper_path(triage_service(request).data_dir, user.tenant_id, reading["doc_ref"])
        try:
            content = storage.read_file(path) if storage.fetch_file(path) else None
        except MissingKey as exc:
            raise ApiError(503, "data_key", str(exc)) from exc
        if not content or not content.startswith(b"%PDF"):
            raise ApiError(404, "not_found", "The paper was not kept as a PDF")
        return Response(content, media_type="application/pdf", headers={"Cache-Control": "no-store"})

    @app.get("/v1/recovery/claims/{claim_ref}/items/{seq}/paper.pdf")
    def portal_pdf(claim_ref: str, seq: int, request: Request, user: User = Depends(require_role("viewer"))):
        """The one file for the payer's portal or the HIS screen (portal mode): a cover with the justification and the
        quotes, then the paper's pages; only once a paper was read as enough and kept (a real organization)."""
        branches.guard_claim(request, user, claim_ref, ("recovery",))
        with request.app.state.sessions() as db:
            reading = triage.stored_resolutions(db, user.tenant_id).get((claim_ref, seq))
            cap = float(triage.recovery_settings(db, user.tenant_id).get("attachment_mb") or pdfout.DEFAULT_CAP_MB)
        if not reading or not reading.get("sufficient") or not (reading.get("justification") or reading.get("correction")):
            raise ApiError(404, "not_found", "No paper read as enough for this line")
        text = (reading.get("justification") or reading.get("correction") or {}).get("en", "")
        quotes = [q.get("quote", "") for q in reading.get("found", [])]
        original = None
        path = (triage.paper_path(triage_service(request).data_dir, user.tenant_id, reading["doc_ref"])
                if reading.get("doc_ref") else None)
        try:
            if path is not None and storage.fetch_file(path):
                original = storage.read_file(path)
        except MissingKey as exc:
            raise ApiError(503, "data_key", str(exc)) from exc
        tools, case, _denied, _row = triage_service(request).one(user.tenant_id, claim_ref, seq)
        doc = next((d for d in case.documents if d.doc_ref == reading.get("doc_ref")), None)
        sections = [s.get("text") or "" for s in (doc.sections if doc else [])]
        title = reading.get("title") or "paper"
        try:
            pdf, notes = pdfout.merged(pdfout.cover_lines(claim_ref, seq, text, quotes, title), original, title, sections,
                                       quotes, cap)
        except pdfout.TooLarge as exc:
            raise ApiError(413, "payload_too_large", str(exc)) from exc
        headers = {"Content-Disposition": f'attachment; filename="{claim_ref}-item{seq}.pdf"',
                   "X-Teriaq-Notes": ",".join(notes)}
        return Response(pdf, media_type="application/pdf", headers=headers)

    # ---- the test bench (a demonstration organization only) -------------------------------------------------------
    def synthetic_only(request: Request, user: User) -> bool:
        settings = request.app.state.settings
        if not settings.platform_tenant or user.tenant_id != settings.platform_tenant or user.role != "admin":
            raise ApiError(403, "forbidden", "Test cases are restricted to the internal platform administrator")
        with request.app.state.sessions() as db:
            if not is_sandbox(db, user.tenant_id):
                raise ApiError(409, "not_synthetic", "The test cases live only in a demonstration organization")
            return bench.written(db, user.tenant_id)

    @app.get("/v1/recovery/bench")
    def recovery_bench(request: Request, run: bool = False, user: User = Depends(require_role("viewer"))):
        """The two-stage intake's test cases (rcm.recovery_agent.evaluation.bench): with `run`, every case sorted by
        this organization's triage and every sample paper read, each compared with the expected answer."""
        loaded = synthetic_only(request, user)
        if not (loaded and run):
            return {"written": loaded, "cases": bench.describe(), "summary": None}
        return json_safe({"written": True, **bench.run_bench(triage_service(request), user.tenant_id, user.user_id)})

    @app.get("/v1/recovery/bench/papers/{key}")
    def recovery_bench_paper(key: str, request: Request, user: User = Depends(require_role("viewer"))):
        """A sample paper as a hospital's system would print it (PDF, Word, text, or a scan)."""
        synthetic_only(request, user)
        found = bench.papers().get(key)
        if found is None:
            raise ApiError(404, "not_found", "No such sample paper")
        content, name, media = bench.paper_file(found[1])
        return Response(content, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/v1/recovery/followup")
    def recovery_followup(request: Request, stage: Literal["to_approve", "to_send", "waiting", "answered", "closed"] | None = None,
                          payer: str | None = None, limit: int = 25, offset: int = 0, site: int | None = None,
                          user: User = Depends(require_role("viewer"))):
        sites = branches.narrow(branches.scope_of(request, user, ("recovery",)), site)
        rows = guarded(lambda: workflow.followup(request.app.state.sessions, user.tenant_id, sites))
        with request.app.state.sessions() as db:
            four_eyes = four_eyes_on(db, user.tenant_id)
        payers = sorted({r["payer"] for r in rows})
        rows = [r for r in rows if payer is None or r["payer"] == payer]
        counts = {s: sum(r["stage"] == s for r in rows) for s in workflow.STAGES}
        late = sum(r["overdue"] for r in rows)
        rows = [r for r in rows if stage is None or r["stage"] == stage]
        start = max(0, offset)
        return json_safe({"claims": rows[start:start + max(1, min(limit, 200))], "total": len(rows),
                          "at_stake": round(sum(r["at_stake"] for r in rows), 2), "payers": payers,
                          "stages": counts, "overdue": late, "four_eyes": four_eyes})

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
        mine = desks_of(request.app.state.sessions, user)
        result = guarded(lambda: service(request).review(user.tenant_id, package_id, action, user.user_id, b.note,
                                                        b.letter_en, b.letter_ar, b.sent_on, four_eyes=four_eyes,
                                                        desks=mine, expected_version=b.version,
                                                        correction_reviews=[c.model_dump() for c in b.correction_reviews],
                                                        require_version=True))
        return result

    @app.post("/v1/recovery/claims/{claim_ref}/responses", status_code=201)
    def record_response(claim_ref: str, body: AnswerIn, request: Request, user: User = Depends(require_role("operator"))):
        """The payer's answer to the last package sent for this claim."""
        items = [i.model_dump() for i in body.items]
        branches.guard_claim(request, user, claim_ref)
        return guarded(lambda: service(request).record_response(user.tenant_id, claim_ref, body.decided_on, items, user.user_id,
                                                                  received_on=body.received_on))
