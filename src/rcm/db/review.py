"""The review queue of unseen names: record counts, list the most frequent."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from rcm.db.models import UnseenName

DEFAULT_LIMIT = 100
MAX_LIMIT = 500


def record_unseen(sessions: sessionmaker[Session], tenant_id: str, counts: Counter) -> None:
    """Add `counts` ({(field, name): lines}) to the tenant's queue, creating rows as needed."""
    if not counts:
        return
    now = datetime.now(UTC)
    with sessions() as db:
        for (field, name), lines in counts.items():
            row = db.scalar(select(UnseenName).where(
                UnseenName.tenant_id == tenant_id, UnseenName.field == field, UnseenName.name == name
            ))
            if row is None:
                db.add(UnseenName(tenant_id=tenant_id, field=field, name=name, lines=lines, first_seen=now, last_seen=now))
            else:
                row.lines += lines
                row.last_seen = now
        db.commit()


def list_unseen(db: Session, tenant_id: str, limit: int = DEFAULT_LIMIT) -> list[dict]:
    limit = max(1, min(limit, MAX_LIMIT))
    rows = db.scalars(
        select(UnseenName).where(UnseenName.tenant_id == tenant_id).order_by(UnseenName.lines.desc(), UnseenName.id).limit(limit)
    )
    return [
        {"field": r.field, "name": r.name, "lines": r.lines, "first_seen": r.first_seen.isoformat(), "last_seen": r.last_seen.isoformat()}
        for r in rows
    ]
