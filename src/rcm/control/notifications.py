"""A durable notification outbox supports retries and marks delivery only after the configured endpoint acknowledges."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import and_, or_, select, update

from rcm.control.models import Notification
from rcm.platform.operations.agent import safe_endpoint


def deliver(sessions, url: str, client=None, at: datetime | None = None) -> dict:
    if not url:
        return {"configured": False, "sent": 0}
    safe_endpoint(url)
    at = at or datetime.now(UTC)
    eligible = or_(and_(Notification.state == "pending", Notification.next_attempt <= at),
                   and_(Notification.state == "sending", Notification.claimed_at < at - timedelta(minutes=2)))
    with sessions() as db:
        ids = list(db.scalars(select(Notification.id).where(eligible).order_by(Notification.created_at).limit(20)))
    own, sent = client is None, 0
    http = client or httpx.Client(timeout=10, follow_redirects=False)
    try:
        for identifier in ids:
            with sessions.begin() as db:
                changed = db.execute(update(Notification).where(Notification.id == identifier, eligible).values(
                    state="sending", claimed_at=at, attempts=Notification.attempts + 1))
                if changed.rowcount != 1:
                    continue
                row = db.get(Notification, identifier)
                payload, attempts = row.payload, row.attempts
            try:
                response = http.post(url, json={"event_id": identifier, **payload},
                                     headers={"Idempotency-Key": identifier})
                response.raise_for_status()
                if not 200 <= response.status_code < 300:
                    raise ValueError("Notification endpoint did not acknowledge delivery")
            except Exception as exc:
                with sessions.begin() as db:
                    db.execute(update(Notification).where(Notification.id == identifier, Notification.state == "sending").values(
                        state="failed" if attempts >= 10 else "pending", last_error=type(exc).__name__[:40],
                        next_attempt=at + timedelta(seconds=min(3600, 30 * 2 ** min(attempts, 7)))))
            else:
                with sessions.begin() as db:
                    db.execute(update(Notification).where(Notification.id == identifier, Notification.state == "sending").values(
                        state="sent", sent_at=at, last_error=None))
                sent += 1
    finally:
        if own:
            http.close()
    return {"configured": True, "sent": sent}
