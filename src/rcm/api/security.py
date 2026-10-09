"""JWT auth, roles, tenant scoping and an in-memory rate limiter."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Depends, Header, HTTPException, Request

ROLES = {"viewer": 1, "operator": 2, "admin": 3}
ALGORITHM = "HS256"


@dataclass(frozen=True)
class User:
    user_id: str
    tenant_id: str
    role: str


class ApiError(HTTPException):
    def __init__(self, status: int, code: str, message: str, details: list | None = None) -> None:
        super().__init__(status_code=status, detail={"code": code, "message": message, "details": details or []})


def create_token(secret: str, user_id: str, tenant_id: str, role: str, minutes: int = 60) -> str:
    claims = {"sub": user_id, "tenant_id": tenant_id, "role": role, "exp": datetime.now(UTC) + timedelta(minutes=minutes)}
    return jwt.encode(claims, secret, algorithm=ALGORITHM)


def decode_token(secret: str, token: str) -> User:
    try:
        claims = jwt.decode(token, secret, algorithms=[ALGORITHM])
        role = claims["role"]
        if role not in ROLES:
            raise KeyError(role)
        return User(claims["sub"], claims["tenant_id"], role)
    except (jwt.PyJWTError, KeyError) as exc:
        raise ApiError(401, "unauthorized", "Invalid or expired token") from exc


def current_user(request: Request, authorization: str | None = Header(default=None)) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise ApiError(401, "unauthorized", "Missing bearer token")
    return decode_token(request.app.state.settings.jwt_secret, authorization.split(" ", 1)[1])


def require_role(role: str):
    def dependency(user: User = Depends(current_user)) -> User:
        if ROLES[user.role] < ROLES[role]:
            raise ApiError(403, "forbidden", f"Requires role {role}")
        return user

    return dependency


class RateLimiter:
    def __init__(self, limit: int, window_seconds: float) -> None:
        self.limit, self.window = limit, window_seconds
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            raise ApiError(429, "rate_limited", "Too many requests")
        q.append(now)
