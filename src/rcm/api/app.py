"""FastAPI application factory."""

from __future__ import annotations

import re
import threading
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import quote

import httpx
from fastapi import BackgroundTasks, Depends, FastAPI, File, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool

from rcm.adapters import sheet as sheet_adapter
from rcm.adapters.canonical import CanonicalRequest
from rcm.admin import branches
from rcm.advice.service import AdviceService
from rcm.api import demo_trials
from rcm.api.admin_routes import register_admin_routes
from rcm.api.api_keys import register_api_key_routes
from rcm.api.auth_routes import register_auth_routes
from rcm.api.code_routes import register_code_routes
from rcm.api.demo_invites import register_demo_invite_routes
from rcm.api.kb_routes import register_kb_routes
from rcm.api.mfa_routes import register_mfa_routes
from rcm.api.owner_routes import register_owner_routes
from rcm.api.plan_routes import register_plan_routes
from rcm.api.products import restrict_routes
from rcm.api.sso_routes import register_sso_routes
from rcm.batch.jobs import run_batch, suffix_for
from rcm.batch.storage import read_file, write_file
from rcm.booking.routes import register_booking_routes
from rcm.booking.service import BookingService
from rcm.claims.service import ClaimsService
from rcm.config import Settings, get_settings
from rcm.config.settings import PROFILE_SERVICES, secret_value
from rcm.db.crypto import MissingKey
from rcm.db.member_history import member_history
from rcm.db.models import Batch, ScoredLine, SupportSession, Tenant, UserAccount
from rcm.db.review import record_unseen
from rcm.db.session import create_schema, make_engine, make_session_factory, schema_profile
from rcm.db.world_models import UploadProfile
from rcm.dictation.service import DictationService
from rcm.jsonutil import json_safe  # noqa: F401  (re-exported)
from rcm.localize.factory import make_localizer
from rcm.logging import configure_logging, get_logger
from rcm.models.registry import Registry
from rcm.models.schemas import ScoreResponse
from rcm.models.service import ScoringService
from rcm.outcomes.appeal import AppealService
from rcm.outcomes.ingest import load_names
from rcm.platform.accounts import bootstrap_admin
from rcm.platform.errors import ApiError, RateLimiter
from rcm.platform.hashing import hash_identifier
from rcm.platform.identity import User, create_token, current_user, require_role
from rcm.platform.metering.routes import register_routes as register_metering_routes
from rcm.platform.metering.service import Meter
from rcm.platform.operations import demo_keys
from rcm.platform.operations.entitlements import stale as entitlements_stale
from rcm.platform.operations.metrics import record_request
from rcm.platform.privacy.routes import register_routes as register_privacy_routes
from rcm.platform.privacy.service import PrivacyService
from rcm.platform.workspaces.routes import register_routes as register_workspace_routes
from rcm.products.claims.api import register_claims_routes
from rcm.products.documentation.api import register_dictation_routes
from rcm.products.insights.api import register_outcome_routes
from rcm.products.prior_auth.api import register_routes as register_scoring_routes
from rcm.products.prior_auth.batches import register_batch_routes, service_of
from rcm.products.prior_auth.mappings import register_mapping_routes
from rcm.products.prior_auth.rules import register_rule_routes
from rcm.products.recovery.api import register_recovery_routes
from rcm.products.recovery.desk_api import register_desk_routes
from rcm.recovery_agent import ocr
from rcm.recovery_agent.agent import PlaybookAgent
from rcm.recovery_agent.cards import seed_library
from rcm.recovery_agent.factory import refiner_factory, reviewer_client
from rcm.recovery_agent.service import RecoveryService
from rcm.recovery_agent.triage import TriageService
from rcm.rules.measure import RuleMeasurer
from rcm.rules.store import RuleStore, seeds_from_yaml
from rcm.services.llm_engine import clients as llm_clients
from rcm.services.s3_storage import configure as configure_store
from rcm.subscriptions.access import SERVICES, service_roles_of, visible_services
from rcm.world.kb import pa_thresholds, seed_official

log = get_logger("rcm.access")
MAX_JSON_BYTES = 1_000_000
# What stays up when a single-service deployment fails closed (no valid entitlement snapshot within the grace): health,
# sign-in and who-am-I (so the app can say why), the public site facts, and the operator's emergency key revocation.
FAIL_OPEN = re.compile(r"^/(healthz|readyz)$|^/v1/(site|auth/.*|me(/(sessions|mfa(/.*)?|trusted-browsers))?"
                       r"|owner/tenants/[^/]+/api-keys/[^/]+/revoke)$")
# on every answer (a route may set its own first): no sniffing a JSON answer as a page, never inside another site's frame,
# no full address sent onwards, no stored copies of patients' data, no camera / microphone / location from an answer
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=(), payment=()",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Cache-Control": "no-store",
}
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PRODUCTS = SERVICES  # what a tenant may have: its subscriptions (rcm.subscriptions), or `tenants.config_json["products"]`


def _error(status: int, code: str, message: str, details: list | None = None) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message, "details": details or []}})


def _support_info(db: Session, session_id: int) -> dict | None:
    """A Teriaq support session (the app shows its banner): when it ends and why it was opened."""
    row = db.get(SupportSession, session_id)
    return json_safe({"session_id": row.id, "ends_at": row.ends_at, "reason": row.reason}) if row is not None else None


def _mfa_info(db: Session, user, tenant: Tenant | None, switched_on: bool) -> dict | None:
    """Whether this person has two-step sign-in and must have it (the app asks them to set it up); none for a demo,
    a key or a support session."""
    from rcm.admin import mfa

    if user.support is not None:
        return None
    row = db.scalar(select(UserAccount).where(UserAccount.username == user.user_id))
    if row is None or row.tenant_id != user.tenant_id:
        return None
    return {"enabled": mfa.enabled(row), "required": mfa.required(row, tenant.config_json if tenant else None, switched_on)}


@asynccontextmanager
async def _demo_key_pull(app: FastAPI) -> AsyncIterator[None]:
    """The demo takes its keys from Control (rcm.platform.operations.demo_keys): a thread of this process pulls them,
    because the demo has no maintenance worker. Any other deployment, and the demo without the Control settings,
    starts nothing."""
    stop = threading.Event()
    if demo_keys.pulls(app.state.settings):
        threading.Thread(target=demo_keys.run, args=(app.state.settings, app.state.sessions, stop), daemon=True,
                         name="demo-key-pull").start()
    if app.state.settings.demo_tenant:  # prospects' own trial spaces end some days after their keys (rcm.api.demo_trials)
        threading.Thread(target=demo_trials.run_retention, args=(app.state.settings, app.state.sessions, stop),
                         daemon=True, name="demo-trial-retention").start()
    try:
        yield
    finally:
        stop.set()


def create_app(
    settings: Settings | None = None, service: ScoringService | None = None, advice: AdviceService | None = None
) -> FastAPI:
    settings = settings or get_settings()
    if (settings.data_dir / ".restore-quarantine").exists():
        raise ValueError("Restored data is quarantined; reconcile privacy deletions before serving it")
    if settings.product_profile == "control":
        raise ValueError("Use rcm.control.app:create_control_app for the independent operator platform")
    products = PROFILE_SERVICES[settings.product_profile]
    configure_logging(settings.log_level, settings.log_json)
    docs = settings.env != "prod"
    app = FastAPI(title="RCM denial prevention", version="0.1.0", docs_url="/docs" if docs else None,
                  redoc_url=None, openapi_url="/openapi.json" if docs else None, lifespan=_demo_key_pull)
    engine = make_engine(secret_value(settings.database_url))
    create_schema(engine, profile=schema_profile(settings))
    app.state.settings = settings
    app.state.sessions = make_session_factory(engine)
    app.state.meter = Meter(app.state.sessions, settings)
    app.state.service = service if "prior_auth" in products else None
    app.state.score_limiter = RateLimiter(60, 60.0)  # people trying the API
    # Arabic names for scored lines and for the payers' answer files
    app.state.localizer = make_localizer(settings, app.state.sessions) if products & {"prior_auth", "insights"} else None
    app.state.advice_limiter = RateLimiter(settings.advice_per_minute, 60.0)
    app.state.advice = advice or AdviceService(
        llm_clients(settings)[0] if settings.product_profile == "suite" else None, settings.llm_judge)
    app.state.appeals = AppealService(app.state.advice.client)
    app.state.rule_store = RuleStore(app.state.sessions, seeds_from_yaml(_rules_path(settings)))
    app.state.rule_measurer = RuleMeasurer(settings.history_path, settings.data_dir / "cache")
    # the package comes from the rules while the person waits; a language model only refines it afterwards
    if "recovery" in products:
        app.state.recovery = RecoveryService(app.state.sessions, PlaybookAgent, refiner_factory(settings))
    # papers are read by rules here (the API waits for no model); their files are kept under the app's data_dir; the
    # clinical reviewer's model, when the owner switched it on, reads kept clinical papers afterwards, in shadow
        app.state.triage = TriageService(app.state.sessions, data_dir=settings.data_dir,
                                         reviewer_client=reviewer_client(settings), secret=secret_value(settings.hash_secret))
    app.state.claims = ClaimsService(app.state.sessions,
                                    settings.registry_dir if "claims" in products else None, secret_value(settings.hash_secret))
    # Insights without the model still cleans answer files with the served model's names (rcm.outcomes.ingest)
    app.state.answer_names = load_names(settings.registry_dir) if "insights" in products else None
    app.state.store = configure_store(settings)  # S3 when a bucket is set (EC2), else data_dir
    app.state.privacy = PrivacyService(app.state.sessions, settings, app.state.store)
    app.state.dictation_limiter = RateLimiter(settings.dictation_per_minute, 60.0)
    # the public site's booking (its own small database; on the server rcm.booking.app serves it instead)
    if settings.product_profile == "suite":
        app.state.booking = BookingService.from_settings(settings)
    app.state.training_options = {}  # tests put a stand-in trainer here (rcm.admin.training.start)
    app.state.sso_http = httpx.Client(follow_redirects=False)  # the hospitals' OpenID providers (tests put a fake here)
    if "documentation" in products:
        # Outside the suite the documentation service loads no prediction model: its check answers "not_assessed".
        app.state.dictation = DictationService(app.state.sessions, settings, lambda: app.state.service,
                                               llm_clients(settings)[0], store=app.state.store,
                                               predict="prior_auth" in products)
    bootstrap_admin(app.state.sessions, settings.bootstrap_admin_username, secret_value(settings.bootstrap_admin_password),
                    settings.bootstrap_admin_tenant)
    try:
        seed_official(app.state.sessions)  # shared NPHIES / CHI sections of the knowledge base (idempotent)
    except Exception as exc:
        log.error("regulation seed failed: %s", type(exc).__name__)
    if "recovery" in products:
        ocr.configure(settings.ocr)  # unavailable engines are reported per paper
        try:
            seed_library(app.state.sessions)  # drafts are never used until approved
        except Exception as exc:
            log.error("criteria card seed failed: %s", type(exc).__name__)
    if settings.demo_tenant:  # a copy of every file a prospect's own trial space uploads (rcm.api.demo_trials)
        app.add_middleware(demo_trials.KeepTrialUploads)
    if settings.cors_origins:  # credentials: the sign-in cookies (rcm.api.grants) when the web app is on another origin
        app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                           allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                           allow_headers=["Authorization", "Content-Type", "X-API-Key", "X-Request-ID", "Idempotency-Key"])

    if "prior_auth" in products and service is None:
        try:
            app.state.service = ScoringService(
                Registry(settings.registry_dir), _rules_path(settings), outlier_cut_boost=settings.outlier_cut_boost,
                novelty_sink=lambda tenant, counts: record_unseen(app.state.sessions, tenant, counts),
                rule_source=app.state.rule_store.active_ruleset,
                threshold_source=lambda tenant: pa_thresholds(app.state.sessions, tenant),
                member_history=member_history(settings, app.state.sessions),
                tenant_models_max=settings.tenant_models_max,
            )
        except Exception as exc:
            log.error("model not loaded: %s", type(exc).__name__)
    elif "prior_auth" in products and service is not None and service.rule_source is None:
        service.rule_source = app.state.rule_store.active_ruleset
    if app.state.service is not None and app.state.service.threshold_source is None:
        app.state.service.threshold_source = lambda tenant: pa_thresholds(app.state.sessions, tenant)

    app.state.entitlements_checked = (float("-inf"), False)  # (when, stale): read again every 10 seconds

    @app.middleware("http")
    async def fail_closed(request: Request, call_next):
        if not FAIL_OPEN.match(request.url.path):
            checked_at, is_stale = request.app.state.entitlements_checked
            if time.monotonic() - checked_at > 10:
                is_stale = entitlements_stale(request.app.state.settings, request.app.state.sessions)
                request.app.state.entitlements_checked = (time.monotonic(), is_stale)
            if is_stale:
                return _error(503, "entitlements_stale",
                              "This service cannot confirm its subscriptions with Teriaq Control; try again later")
        return await call_next(request)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
        started = time.perf_counter()
        declared = request.headers.get("content-length")
        # file uploads (multipart) are limited by their routes; this cap is for JSON bodies
        upload = request.url.path.endswith("/upload") or request.headers.get("content-type", "").startswith("multipart/form-data")
        if declared and declared.isdigit() and int(declared) > MAX_JSON_BYTES and not upload:
            response = _error(413, "payload_too_large", "Request body is too large")
        else:
            try:
                response = await call_next(request)
            except Exception as exc:
                log.error("unhandled %s", type(exc).__name__)
                response = _error(500, "internal_error", "Internal server error")
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Response-Time-Ms"] = f"{(time.perf_counter() - started) * 1000:.1f}"
        for name, value in SECURITY_HEADERS.items():
            if name != "Content-Security-Policy" or not request.url.path.startswith("/docs"):  # dev's API page
                response.headers.setdefault(name, value)
        if settings.env == "prod" and request.headers.get("x-forwarded-proto", request.url.scheme) == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        # Route templates omit claim references and the secret tokens in physician links. Unknown URLs can contain
        # the same identifiers, so they receive a fixed label rather than being copied into operational logs.
        route_path = getattr(request.scope.get("route"), "path", "<unmatched>")
        try:
            record_request(app.state.sessions, request.method, route_path, response.status_code,
                           (time.perf_counter() - started) * 1000)
        except Exception as exc:
            log.error("request metric failed: %s", type(exc).__name__)
        log.info("%s %s %s %.1fms", request.method, route_path, response.status_code,
                 (time.perf_counter() - started) * 1000, extra={"request_id": request_id})
        return response

    @app.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError):
        d: dict = exc.detail if isinstance(exc.detail, dict) else {"code": "error", "message": str(exc.detail), "details": []}
        return _error(exc.status_code, d["code"], d["message"], d["details"])

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        details = [{"path": ".".join(str(p) for p in e["loc"]), "type": e["type"]} for e in exc.errors()]
        return _error(422, "validation_error", "Request validation failed", details)

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception):
        log.error("unhandled %s", type(exc).__name__)
        return _error(500, "internal_error", "Internal server error")

    def get_db(request: Request):
        session: Session = request.app.state.sessions()
        try:
            yield session
        finally:
            session.close()

    def get_service(request: Request) -> ScoringService:
        if request.app.state.service is None:
            raise ApiError(503, "model_unavailable", "The model is not loaded")
        return request.app.state.service

    register_mapping_routes(app, get_db, get_service)
    register_rule_routes(app, get_db, get_service)
    register_kb_routes(app, get_db)
    register_recovery_routes(app)
    register_desk_routes(app)
    register_claims_routes(app)
    register_code_routes(app)
    register_dictation_routes(app, get_db)
    register_api_key_routes(app)
    register_auth_routes(app)
    register_demo_invite_routes(app)
    register_admin_routes(app)
    register_owner_routes(app)
    register_mfa_routes(app)
    register_sso_routes(app)
    register_plan_routes(app)
    register_metering_routes(app)
    register_workspace_routes(app)
    register_privacy_routes(app)
    register_booking_routes(app)

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz(request: Request):
        if "prior_auth" in products and request.app.state.service is None:
            return _error(503, "not_ready", "Model not loaded")
        try:
            with request.app.state.sessions() as db:
                db.execute(select(1))
        except Exception:
            return _error(503, "not_ready", "Database unavailable")
        return {"status": "ready"}

    @app.get("/v1/me")
    def me(request: Request, user: User = Depends(require_role("viewer")), db: Session = Depends(get_db)):
        """Who is calling, the services they see (the tenant's usable subscriptions that this person was given), and
        each subscription's state and end date (the app warns before the end)."""
        tenant = db.get(Tenant, user.tenant_id)
        settings = request.app.state.settings
        access, shown = visible_services(request.app.state.sessions, user.tenant_id, user.user_id,
                                        allow_legacy=settings.product_profile == "suite" or settings.env != "prod")
        shown = [s for s in shown if s in products]
        today = datetime.now(UTC).date()
        return {"user": user.user_id, "name": user.name or user.user_id, "role": user.role, "console": user.console,
                "tenant_id": user.tenant_id, "tenant_name": tenant.name if tenant is not None else user.tenant_id,
                "products": shown,
                "subscriptions": [json_safe(a.as_dict(today)) for s, a in access.items()
                                  if s in products and (s in shown or not a.usable)],
                # a prospect's own trial space in the demo: the app says its uploads are kept (rcm.api.demo_trials)
                "trial_space": demo_trials.is_trial(user.tenant_id),
                "platform_owner": bool(settings.platform_tenant) and user.tenant_id == settings.platform_tenant
                and user.role == "admin" and user.console == "admin",
                "support": _support_info(db, user.support) if user.support else None,
                "mfa": _mfa_info(db, user, tenant, settings.mfa_required),
                # the person's role in each service they see (docs/ARCHITECTURE.md, "Access model"): the app hides what it does not allow
                "service_roles": service_roles_of(request.app.state.sessions, user, shown),
                "tenant_kind": tenant.kind if tenant is not None else "hospital"}

    register_scoring_routes(app, get_db, get_service, lambda *args: _store(*args))

    MAX_UPLOAD = 50_000_000

    @app.post("/v1/batches", status_code=202)
    async def upload_batch(request: Request, background: BackgroundTasks, file: UploadFile = File(...),
                           lang: Literal["en", "ar"] = "en", kind: Literal["audit", "adjudicated"] = "audit",
                           site_id: int | None = None,
                           user: User = Depends(require_role("operator")), db: Session = Depends(get_db)):
        # Prior-authorization files need the model; the payers' answer files (Insights) are read without it.
        if kind == "audit":
            if "prior_auth" not in products:
                raise ApiError(403, "service_unavailable", "This deployment takes only the payers' answer files")
            get_service(request)
        content = await file.read(MAX_UPLOAD + 1)
        if len(content) > MAX_UPLOAD:
            raise ApiError(413, "payload_too_large", "File is larger than 50 MB")
        if db.get(Tenant, user.tenant_id) is None:
            db.add(Tenant(id=user.tenant_id, name=user.tenant_id))
            db.commit()
        suffix = suffix_for(file.filename)
        # a hospital's own sheet (other headers, a title row, merged cells) is rewritten in the export layout with the
        # column mapper and the layouts this organization confirmed; the export itself is stored as it came
        def saved_layout(signature: str) -> dict | None:
            try:
                with request.app.state.sessions() as own:
                    profile = own.scalar(select(UploadProfile).where(
                        UploadProfile.tenant_id == user.tenant_id, UploadProfile.kind == "claims",
                        UploadProfile.signature == signature))
            except SQLAlchemyError:  # a deployment whose database has no saved layouts (Insights alone)
                return None
            return None if profile is None else {"mapping": profile.mapping.get("fields", {}),
                                                 "date_order": profile.mapping.get("date_order"), "name": profile.name}

        try:
            converted = await run_in_threadpool(sheet_adapter.to_export, content, file.filename or "", saved_layout)
        except sheet_adapter.LayoutError as exc:
            raise ApiError(422, "layout_not_recognized", str(exc), [exc.proposal] if exc.proposal else []) from exc
        if converted is not None:
            content, suffix = converted[0], ".xlsx"
        site = branches.upload_site(db, user.tenant_id, branches.reach(db, user, [service_of(kind)]), site_id)  # its branch
        batch = Batch(tenant_id=user.tenant_id, filename=(file.filename or "upload")[:255], created_by=user.user_id, lang=lang,
                      kind=kind, site_id=site)
        db.add(batch)
        db.commit()
        work_dir = _work_dir(request)
        work_dir.mkdir(parents=True, exist_ok=True)
        write_file(work_dir / f"{batch.id}.input{suffix}", content)  # encrypted when a data key is set
        if settings.batch_mode == "inline":
            background.add_task(_run_batch_task, batch.id, suffix, work_dir, lang)
        return {"batch_id": batch.id, "status": batch.status, "kind": batch.kind, "site_id": batch.site_id}

    def _work_dir(request: Request):
        return request.app.state.settings.data_dir / "batches"

    register_batch_routes(app, get_db, _work_dir)
    register_outcome_routes(app, get_db, _work_dir, secret_value(settings.hash_secret))

    def _run_batch_task(batch_id: str, suffix: str, work_dir, lang: str) -> None:
        run_batch(batch_id, app.state.sessions, app.state.service, work_dir, suffix, lang, app.state.localizer,
                  app.state.answer_names)

    def _owned_batch(db: Session, user: User, batch_id: str) -> Batch:
        batch = db.get(Batch, batch_id)
        if batch is None or batch.tenant_id != user.tenant_id or not branches.visible(
                batch.site_id, branches.reach(db, user, [service_of(batch.kind)])):
            raise ApiError(404, "not_found", "Batch not found")
        return batch

    @app.get("/v1/batches/{batch_id}")
    def batch_status(batch_id: str, user: User = Depends(require_role("viewer")), db: Session = Depends(get_db)):
        b = _owned_batch(db, user, batch_id)
        return {"batch_id": b.id, "status": b.status, "rows_total": b.rows_total, "rows_done": b.rows_done,
                "error": b.error_message, "filename": b.filename, "kind": b.kind, "site_id": b.site_id}

    @app.get("/v1/batches/{batch_id}/result")
    def batch_result(batch_id: str, user: User = Depends(require_role("viewer")), db: Session = Depends(get_db)):
        b = _owned_batch(db, user, batch_id)
        if b.status != "done" or not b.result_path:
            raise ApiError(409, "not_ready", "The result is not ready")
        try:
            content = read_file(b.result_path)
        except MissingKey as exc:
            raise ApiError(503, "data_key", str(exc)) from exc
        name = f"rcm_{b.filename.rsplit('.', 1)[0]}.xlsx"
        quoted = quote(name)  # an Arabic file name goes in the RFC 5987 form, as FileResponse did
        disposition = f"attachment; filename*=utf-8''{quoted}" if quoted != name else f'attachment; filename="{name}"'
        return Response(content, media_type=XLSX_TYPE, headers={"Content-Disposition": disposition})

    if settings.env == "dev":
        @app.post("/v1/dev/token")
        def dev_token(user_id: str = "dev", tenant_id: str = "demo", role: str = "admin"):
            console = "admin" if role == "admin" else "app"
            return {"access_token": create_token(secret_value(settings.jwt_secret), user_id, tenant_id, role, console=console)}

    restrict_routes(app, settings.product_profile)
    return app


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _rules_path(settings: Settings) -> str | None:
    path = settings.rules_dir / "rules.yaml"
    return str(path) if path.exists() else None


def _store(db: Session, secret: str, body: CanonicalRequest, result: ScoreResponse) -> None:
    by_id = {ln.line_id: ln for ln in body.lines}
    for out in result.lines:
        src = by_id[out.line_id]
        db.add(ScoredLine(
            tenant_id=body.tenant_id,
            member_key=("p:" + hash_identifier(src.patient_id.strip(), f"{secret}:{body.tenant_id}:member")[:32]) if src.patient_id and src.patient_id.strip() else None,
            request_hash=hash_identifier(src.request_id, secret),
            line_hash=hash_identifier(f"{src.request_id}|{out.line_id}", secret), light=out.light, p_cut=out.p_cut,
            p_reject=out.p_reject, model_used=out.model_used, clinical_quality=out.clinical_quality,
            rules_fired_ids=[r.id for r in out.rules_fired], model_version=result.model.version,
            has_icd=bool(src.icd_codes), has_text=bool(src.chief_complaint), has_age=src.age_years is not None,
            created_at=datetime.now(UTC),
        ))
    db.commit()


__all__ = ["create_app", "sessionmaker", "current_user"]
