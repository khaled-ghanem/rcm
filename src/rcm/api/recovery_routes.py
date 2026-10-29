"""Recovery workflow routes: the work queue of denied claims, the agent's packages, human review and payer answers, and
the two-stage intake (docs/recovery_two_stage.md): every denied line sorted into ready / one paper / close / review, and
the one paper a line needs read when a person uploads it.

Reading needs viewer; preparing, reviewing, recording answers and reading a paper need operator (the claims team).
Nothing is sent to a payer from here: "sent" records that a person sent the approved package.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any, Literal
from urllib.parse import quote

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from rcm.admin import branches
from rcm.api.plan_routes import four_eyes_on
from rcm.api.security import ApiError, User, require_role
from rcm.db.crypto import MissingKey
from rcm.jsonutil import json_safe
from rcm.recovery_agent import extract, triage
from rcm.recovery_agent.evaluation import bench
from rcm.recovery_agent.service import FourEyes, NotFound, RecoveryError, RecoveryService
from rcm.world import kb

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_PASTED = 100_000  # characters of a pasted paper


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

    # ---- the two-stage intake -----------------------------------------------------------------------------------
    def triage_service(request: Request) -> triage.TriageService:
        return request.app.state.triage

    def triage_lines(request: Request, user: User, site: int | None) -> list[dict]:
        sites = branches.narrow(branches.scope_of(request, user, ("recovery",)), site)
        try:
            return triage_service(request).items(user.tenant_id, sites)
        except MissingKey as exc:
            raise ApiError(503, "data_key", str(exc)) from exc

    def matching(lines: list[dict], bucket: str | None, payer: str | None, owner: str | None, q: str | None) -> list[dict]:
        needle = (q or "").strip().upper()
        return [x for x in lines if (bucket is None or x["bucket"] == bucket) and (payer is None or x["payer"] == payer)
                and (owner is None or x["owner"] == owner)
                and (not needle or needle in f"{x['claim_ref']} {x['service_code']} {x['service_name']} {x['code'] or ''}"
                     .upper())]

    @app.get("/v1/recovery/triage")
    def recovery_triage(request: Request, bucket: Literal["ready", "document", "close", "review"] | None = None,
                        payer: str | None = None, owner: str | None = None, q: str | None = None, limit: int = 50,
                        offset: int = 0, site: int | None = None, user: User = Depends(require_role("viewer"))):
        """Every denied line sorted the way a denial specialist sorts it (stage 1): `summary` counts every line of
        the branches in reach, `lines` / `total` the ones matching the filters, most urgent first."""
        lines = triage_lines(request, user, site)
        rows = matching(lines, bucket, payer, owner, q)
        with request.app.state.sessions() as db:
            synthetic = kb.is_sandbox(db, user.tenant_id)
        start = max(0, offset)
        return json_safe({"summary": triage.summarize(lines), "lines": rows[start:start + max(1, min(limit, 500))],
                          "total": len(rows), "payers": sorted({x["payer"] for x in lines}), "synthetic": synthetic})

    @app.get("/v1/recovery/triage.xlsx")
    def recovery_triage_workbook(request: Request, lang: Literal["en", "ar"] = "en",
                                 bucket: Literal["ready", "document", "close", "review"] | None = None,
                                 payer: str | None = None, owner: str | None = None, q: str | None = None,
                                 site: int | None = None, user: User = Depends(require_role("viewer"))):
        """The triage as a workbook: the lines, then the justifications and the doctors' queries."""
        rows = matching(triage_lines(request, user, site), bucket, payer, owner, q)
        name = "فرز_المرفوضات.xlsx" if lang == "ar" else "denial_triage.xlsx"
        quoted = quote(name)
        disposition = f"attachment; filename*=utf-8''{quoted}" if quoted != name else f'attachment; filename="{name}"'
        return Response(triage.export(rows, lang), media_type=XLSX_TYPE, headers={"Content-Disposition": disposition})

    @app.post("/v1/recovery/claims/{claim_ref}/items/{seq}/evaluate")
    async def evaluate_paper(claim_ref: str, seq: int, request: Request, file: UploadFile | None = File(default=None),
                             text: str | None = Form(default=None), doc_ref: str | None = Form(default=None),
                             user: User = Depends(require_role("operator"))):
        """Stage 2: the one paper this line needs (an uploaded PDF, Word or text file, pasted text, or `doc_ref`, a
        paper already on file) read against what the agent asked for: enough -> the justification and the NPHIES
        Communication; not enough -> the question to the treating doctor. Kept (encrypted) only for a real
        organization."""
        branches.guard_claim(request, user, claim_ref, ("recovery",))
        sections: list[tuple[str, str]] | None = None  # None with doc_ref: the paper on file is read
        title, content_type = "", "text/plain"
        if doc_ref:
            sections = None
        elif file is not None and file.filename:
            content = await file.read(extract.MAX_BYTES + 1)
            try:
                sections = extract.sections_of(content, file.filename)
            except extract.Unreadable as exc:
                raise ApiError(422, "unreadable_document", str(exc), [{"ar": exc.ar}]) from exc
            title, content_type = file.filename[:300], extract.content_type(file.filename)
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
                                    content_type=content_type, doc_ref=doc_ref or None)
            except triage.NotDenied as exc:
                raise ApiError(404, "not_found", "No denied line with this claim and item") from exc
            except triage.NoPaperNeeded as exc:
                raise ApiError(409, "no_paper_needed", "This line does not wait for a paper") from exc
            except MissingKey as exc:
                raise ApiError(503, "data_key", str(exc)) from exc
            except kb.KbError as exc:  # prod without RCM_DATA_KEY: clinical text is never kept in the clear
                raise ApiError(503, "data_key", str(exc)) from exc

        return json_safe(await run_in_threadpool(run))

    # ---- the test bench (a demonstration organization only) -------------------------------------------------------
    def synthetic_only(request: Request, user: User) -> bool:
        with request.app.state.sessions() as db:
            if not kb.is_sandbox(db, user.tenant_id):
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
