"""FastAPI application factory."""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import BackgroundTasks, Depends, FastAPI, File, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.orm import Session, sessionmaker

from rcm.adapters.canonical import CanonicalRequest
from rcm.api.batch_routes import register_batch_routes
from rcm.api.mapping_routes import register_mapping_routes
from rcm.api.schemas import ScoreResponse
from rcm.api.security import ApiError, RateLimiter, User, create_token, current_user, require_role
from rcm.batch.jobs import run_batch, suffix_for
from rcm.config import Settings, get_settings
from rcm.data.privacy import hash_identifier
from rcm.db.aliases import load_aliases
from rcm.db.models import AuditLog, Batch, ScoredLine, Tenant
from rcm.db.review import list_unseen, record_unseen
from rcm.db.session import create_schema, make_engine, make_session_factory
from rcm.jsonutil import json_safe  # noqa: F401  (re-exported)
from rcm.logging import configure_logging, get_logger
from rcm.models.registry import Registry
from rcm.models.service import ScoringService

log = get_logger("rcm.access")
MAX_JSON_BYTES = 1_000_000


def _error(status: int, code: str, message: str, details: list | None = None) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message, "details": details or []}})


def create_app(settings: Settings | None = None, service: ScoringService | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_json)
    docs = settings.env != "prod"
    app = FastAPI(title="RCM denial prevention", version="0.1.0", docs_url="/docs" if docs else None,
                  redoc_url=None, openapi_url="/openapi.json" if docs else None)
    engine = make_engine(settings.database_url)
    create_schema(engine)
    app.state.settings = settings
    app.state.sessions = make_session_factory(engine)
    app.state.service = service
    app.state.score_limiter = RateLimiter(60, 60.0)
    if settings.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])

    if service is None:
        try:
            app.state.service = ScoringService(
                Registry(settings.registry_dir), _rules_path(settings), outlier_cut_boost=settings.outlier_cut_boost,
                novelty_sink=lambda tenant, counts: record_unseen(app.state.sessions, tenant, counts),
            )
        except Exception as exc:
            log.error("model not loaded: %s", type(exc).__name__)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
        started = time.perf_counter()
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > MAX_JSON_BYTES and not request.url.path.endswith("/upload"):
            response = _error(413, "payload_too_large", "Request body is too large")
        else:
            response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        log.info("%s %s %s %.1fms", request.method, request.url.path, response.status_code,
                 (time.perf_counter() - started) * 1000, extra={"request_id": request_id})
        return response

    @app.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError):
        d = exc.detail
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

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz(request: Request):
        if request.app.state.service is None:
            return _error(503, "not_ready", "Model not loaded")
        return {"status": "ready"}

    @app.get("/v1/me")
    def me(user: User = Depends(require_role("viewer"))):
        return {"user": user.user_id, "role": user.role, "tenant_id": user.tenant_id}

    @app.post("/v1/score", response_model=ScoreResponse)
    def score(body: CanonicalRequest, request: Request, lang: Literal["en", "ar"] = "en",
              user: User = Depends(require_role("operator")),
              svc: ScoringService = Depends(get_service), db: Session = Depends(get_db)):
        request.app.state.score_limiter.check(user.user_id)
        if body.tenant_id != user.tenant_id:
            raise ApiError(403, "forbidden", "Tenant mismatch")
        result = svc.score_request(body, lang, load_aliases(db, user.tenant_id))
        try:
            _store(db, settings.hash_secret, body, result)
        except Exception as exc:
            db.rollback()
            log.error("audit write failed: %s", type(exc).__name__)
        return result

    @app.get("/v1/review/names")
    def review_names(limit: int = 100, user: User = Depends(require_role("operator")), db: Session = Depends(get_db)):
        """Names the model has not seen (payer, department, service), most frequent first."""
        return {"names": list_unseen(db, user.tenant_id, limit)}

    @app.get("/v1/models")
    def models(user: User = Depends(require_role("viewer")), svc: ScoringService = Depends(get_service)):
        full = svc.predictor.full
        return {
            "model": svc.model_info.model_dump(), "metrics": json_safe(full.metrics), "thresholds": json_safe(full.thresholds),
            "defect_months": sorted(svc.defect_months),
            "rules": [{"id": r.id, "title": r.title, "action": r.action, "family": r.family, "stats": r.stats}
                      for r in svc.rules.rules],
        }

    @app.post("/v1/admin/reload")
    def reload(request: Request, user: User = Depends(require_role("admin")), svc: ScoringService = Depends(get_service),
               db: Session = Depends(get_db)):
        try:
            svc.reload()
        except Exception as exc:
            db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="reload_failed",
                            object_type="model", object_id="-", ip=_ip(request)))
            db.commit()
            raise ApiError(500, "reload_failed", "Reload failed; the previous model keeps serving") from exc
        db.add(AuditLog(tenant_id=user.tenant_id, user_id=user.user_id, action="reload", object_type="model",
                        object_id=svc.model_info.version, ip=_ip(request)))
        db.commit()
        return {"status": "reloaded", "version": svc.model_info.version}

    MAX_UPLOAD = 50_000_000

    @app.post("/v1/batches", status_code=202)
    async def upload_batch(request: Request, background: BackgroundTasks, file: UploadFile = File(...),
                           lang: Literal["en", "ar"] = "en",
                           user: User = Depends(require_role("operator")), svc: ScoringService = Depends(get_service),
                           db: Session = Depends(get_db)):
        content = await file.read(MAX_UPLOAD + 1)
        if len(content) > MAX_UPLOAD:
            raise ApiError(413, "payload_too_large", "File is larger than 50 MB")
        if db.get(Tenant, user.tenant_id) is None:
            db.add(Tenant(id=user.tenant_id, name=user.tenant_id))
            db.commit()
        suffix = suffix_for(file.filename)
        batch = Batch(tenant_id=user.tenant_id, filename=(file.filename or "upload")[:255], created_by=user.user_id, lang=lang)
        db.add(batch)
        db.commit()
        work_dir = _work_dir(request)
        work_dir.mkdir(parents=True, exist_ok=True)
        (work_dir / f"{batch.id}.input{suffix}").write_bytes(content)
        if settings.batch_mode == "inline":
            background.add_task(_run_batch_task, batch.id, suffix, work_dir, lang)
        return {"batch_id": batch.id, "status": batch.status}

    def _work_dir(request: Request):
        return request.app.state.settings.data_dir / "batches"

    register_batch_routes(app, get_db, _work_dir)

    def _run_batch_task(batch_id: str, suffix: str, work_dir, lang: str) -> None:
        run_batch(batch_id, app.state.sessions, app.state.service, work_dir, suffix, lang)

    def _owned_batch(db: Session, user: User, batch_id: str) -> Batch:
        batch = db.get(Batch, batch_id)
        if batch is None or batch.tenant_id != user.tenant_id:
            raise ApiError(404, "not_found", "Batch not found")
        return batch

    @app.get("/v1/batches/{batch_id}")
    def batch_status(batch_id: str, user: User = Depends(require_role("viewer")), db: Session = Depends(get_db)):
        b = _owned_batch(db, user, batch_id)
        return {"batch_id": b.id, "status": b.status, "rows_total": b.rows_total, "rows_done": b.rows_done,
                "error": b.error_message, "filename": b.filename}

    @app.get("/v1/batches/{batch_id}/result")
    def batch_result(batch_id: str, user: User = Depends(require_role("viewer")), db: Session = Depends(get_db)):
        b = _owned_batch(db, user, batch_id)
        if b.status != "done" or not b.result_path:
            raise ApiError(409, "not_ready", "The result is not ready")
        return FileResponse(b.result_path, filename=f"rcm_{b.filename.rsplit('.', 1)[0]}.xlsx")

    if settings.env == "dev":
        @app.post("/v1/dev/token")
        def dev_token(user_id: str = "dev", tenant_id: str = "demo", role: str = "admin"):
            return {"access_token": create_token(settings.jwt_secret, user_id, tenant_id, role)}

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
            tenant_id=body.tenant_id, request_hash=hash_identifier(src.request_id, secret),
            line_hash=hash_identifier(f"{src.request_id}|{out.line_id}", secret), light=out.light, p_cut=out.p_cut,
            p_reject=out.p_reject, model_used=out.model_used, clinical_quality=out.clinical_quality,
            rules_fired_ids=[r.id for r in out.rules_fired], model_version=result.model.version,
            has_icd=bool(src.icd_codes), has_text=bool(src.chief_complaint), has_age=src.age_years is not None,
            created_at=datetime.now(UTC),
        ))
    db.commit()


__all__ = ["create_app", "sessionmaker", "current_user"]
