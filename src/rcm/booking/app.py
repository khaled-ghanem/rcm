"""The booking service on its own: the public site's API without the platform (no models, no platform database).

    uvicorn rcm.booking.app:create_booking_app --factory --port 8100

On the server nginx sends /v1/site and /v1/booking here, so the marketing site and its booking keep working while the
platform's API is stopped or rebuilt. Same settings (.env) and error shape as the platform.
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from rcm.booking.routes import register_booking_routes
from rcm.booking.service import BookingService
from rcm.config import Settings, get_settings
from rcm.logging import configure_logging, get_logger
from rcm.platform.errors import ApiError, error_response

log = get_logger("booking")
MAX_BODY_BYTES = 64 * 1024  # a booking form, or Paymob's transaction notification


def create_booking_app(settings: Settings | None = None, booking: BookingService | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_json)
    app = FastAPI(title="Teriaq booking", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.booking = booking or BookingService.from_settings(settings)
    if settings.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])

    @app.middleware("http")
    async def guard(request: Request, call_next):
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
            response = error_response(413, "payload_too_large", "Request body is too large")
        else:
            response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError):
        # ApiError always sets a dict (HTTPException types it as str)
        d: dict = exc.detail  # type: ignore[assignment]
        return error_response(exc.status_code, d["code"], d["message"], d["details"])

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        details = [{"path": ".".join(str(p) for p in e["loc"]), "type": e["type"]} for e in exc.errors()]
        return error_response(422, "validation_error", "Request validation failed", details)

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception):
        log.error("unhandled %s", type(exc).__name__)
        return error_response(500, "internal_error", "Internal server error")

    @app.get("/healthz")
    def healthz():
        return {"status": "ok", "booking_open": app.state.booking.is_open}

    register_booking_routes(app)
    return app
