"""Shared HTTP error shape and request metadata without copying patient URLs or body values into logs."""

from __future__ import annotations

import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError

from rcm.platform.errors import ApiError, error_response
from rcm.platform.operations.metrics import record_request


def install_http(app: FastAPI) -> None:
    log = logging.getLogger("rcm.http")

    @app.middleware("http")
    async def context(request: Request, call_next):
        request_id = str(uuid.uuid4())
        started = time.perf_counter()
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > 1_000_000:
            response = error_response(413, "payload_too_large", "Request body is too large")
        else:
            try:
                response = await call_next(request)
            except Exception as exc:
                log.error("unhandled %s", type(exc).__name__)
                response = error_response(500, "internal_error", "Internal server error")
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        route = getattr(request.scope.get("route"), "path", "<unmatched>")
        try:
            record_request(app.state.sessions, request.method, route, response.status_code,
                           (time.perf_counter() - started) * 1000)
        except Exception as exc:
            log.error("request metric failed: %s", type(exc).__name__)
        log.info("%s %s %s %.1fms", request.method, route, response.status_code,
                 (time.perf_counter() - started) * 1000, extra={"request_id": request_id})
        return response

    @app.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError):
        detail: dict = exc.detail if isinstance(exc.detail, dict) else {"code": "error", "message": str(exc.detail), "details": []}
        return error_response(exc.status_code, detail["code"], detail["message"], detail["details"])

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError):
        return error_response(422, "validation_error", "Request validation failed",
                              [{"path": ".".join(str(x) for x in e["loc"]), "type": e["type"]} for e in exc.errors()])

    @app.exception_handler(Exception)
    async def failed(_: Request, exc: Exception):
        log.error("unhandled %s", type(exc).__name__)
        return error_response(500, "internal_error", "Internal server error")
