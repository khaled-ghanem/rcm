"""The API's error shape and its request limiter, in a module of their own: the booking service of the public site
(rcm.booking) answers the same way without loading the platform (pandas, the models). rcm.api.security re-exports
both, so the platform's imports stay as they were.

Every error is {"error": {"code", "message", "details"}}.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import HTTPException
from fastapi.responses import JSONResponse


class ApiError(HTTPException):
    def __init__(self, status: int, code: str, message: str, details: list | None = None) -> None:
        super().__init__(status_code=status, detail={"code": code, "message": message, "details": details or []})


def error_response(status: int, code: str, message: str, details: list | None = None) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message, "details": details or []}})


class RateLimiter:
    def __init__(self, limit: int, window_seconds: float) -> None:
        self.limit, self.window = limit, window_seconds
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        self.refuse_if_full(key)
        self.add(key)

    def refuse_if_full(self, key: str) -> None:
        """429 when `key` already used its share of the window (without counting this call)."""
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            raise ApiError(429, "rate_limited", "Too many requests")

    def add(self, key: str) -> None:
        self.hits[key].append(time.monotonic())

    def forget(self, key: str) -> None:
        """A fresh start for `key` (an administrator reset it)."""
        self.hits.pop(key, None)
