"""Persistent counters use route templates and totals only; never URLs, request bodies or patient attributes."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import case

from rcm.platform.operations.models import ActivationEvent, RequestMetric
from rcm.platform.sql import insert_for


def record_request(sessions, method: str, route: str, status: int, elapsed_ms: float) -> None:
    if not route.startswith("/v1/") and route != "<unmatched>":
        return
    values = {"minute": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M"), "method": method[:8],
              "route": route[:180], "status": status, "requests": 1, "duration_ms": max(0, int(elapsed_ms)),
              "max_ms": max(0, int(elapsed_ms))}
    with sessions.begin() as db:
        statement = insert_for(db, RequestMetric).values(**values)
        db.execute(statement.on_conflict_do_update(index_elements=["minute", "method", "route", "status"], set_={
            "requests": RequestMetric.requests + 1, "duration_ms": RequestMetric.duration_ms + values["duration_ms"],
            "max_ms": case((RequestMetric.max_ms < values["max_ms"], values["max_ms"]), else_=RequestMetric.max_ms)}))


def activate(db, tenant: str, service: str, event: str) -> None:
    from rcm.platform.sandbox import is_sandbox

    if is_sandbox(db, tenant):
        return
    db.execute(insert_for(db, ActivationEvent).values(tenant_id=tenant, service=service, event=event).on_conflict_do_nothing())
