"""The tenant's member history for cross-request rules: who had which service on which date, as HMACs only.

A rule such as "the same service for the same member within 14 days" needs the member's earlier requests, which are
usually in another file or another API call. Scoring keeps (member HMAC, service, date, request HMAC) per tenant in
`member_events` and reads it back for the members of the next request (roadmap: "Patient key", decided 2026-10-22).

* The member key is an HMAC of the patient id (else of the pseudo key, marked as such) with the deployment secret and
  the tenant, so the same patient matches across one hospital's files and never across hospitals; the id itself is
  never stored or logged. The request is an HMAC as well; it lets a file scored twice not count itself.
* Rows older than `keep_days` are deleted when new ones are written.
* Reading or writing the history never stops scoring: on a database error the line keeps its one-file features and the
  error type is logged (`ScoringService`).
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from datetime import UTC, datetime, timedelta

import pandas as pd
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from rcm.adapters.canonical import REQUEST_REF
from rcm.config.settings import secret_value
from rcm.data.member_key import REPEAT_WINDOW_DAYS, build_member_key, merge_history
from rcm.db.models import MemberEvent
from rcm.platform.hashing import hash_identifier

DEFAULT_KEEP_DAYS = 120
CHUNK = 500  # keys per IN (...) and rows per insert


def _chunks(items: list, size: int = CHUNK) -> Iterator[list]:
    for start in range(0, len(items), size):
        yield items[start:start + size]


class MemberHistory:
    def __init__(self, sessions: sessionmaker[Session], secret: str, keep_days: int = DEFAULT_KEEP_DAYS,
                 window_days: int = REPEAT_WINDOW_DAYS) -> None:
        self.sessions = sessions
        self.secret = secret
        self.keep_days = keep_days
        self.window_days = window_days

    def _space(self, tenant_id: str) -> str:
        return f"{self.secret}:{tenant_id}:member"

    def keys(self, clean: pd.DataFrame, raw: pd.DataFrame | None, tenant_id: str) -> pd.DataFrame:
        """member_key (HMAC) and member_key_source per line, plus request_hash."""
        keys = build_member_key(clean, raw, secret=self._space(tenant_id))
        requests = clean["request_key"].astype(object)
        if raw is not None and REQUEST_REF in raw.columns:  # an API call: the hospital's request id is the identity
            ref = raw[REQUEST_REF].reindex(clean.index).astype(object)
            requests = ref.where(ref.notna() & ref.ne(""), requests)
        digest = {r: hash_identifier(str(r), self._space(tenant_id) + ":request")[:32] for r in requests.dropna().unique()}
        keys["request_hash"] = requests.map(digest)
        return keys

    def load(self, tenant_id: str, members: Iterable[str], start: datetime, end: datetime) -> pd.DataFrame:
        wanted = sorted({m for m in members if isinstance(m, str)})
        rows: list[tuple] = []
        with self.sessions() as db:
            for part in _chunks(wanted):
                rows += db.execute(select(MemberEvent.member_key, MemberEvent.service_key, MemberEvent.event_date,
                                          MemberEvent.request_hash).where(
                    MemberEvent.tenant_id == tenant_id, MemberEvent.member_key.in_(part),
                    MemberEvent.event_date >= start.date(), MemberEvent.event_date <= end.date())).all()
        return pd.DataFrame(rows, columns=["member_key", "service_key", "event_date", "request_hash"])

    def apply(self, clean: pd.DataFrame, raw: pd.DataFrame | None, tenant_id: str) -> pd.DataFrame:
        """`clean` with its repeat features counting the tenant's stored history too (unchanged when there is none)."""
        if len(clean) == 0 or "event_dt" not in clean:
            return clean
        keys = self.keys(clean, raw, tenant_id)
        member = keys["member_key"]
        dates = clean["event_dt"].dropna()
        if member.notna().sum() == 0 or dates.empty:
            return clean
        history = self.load(tenant_id, member.dropna().unique(), dates.min() - timedelta(days=self.window_days), dates.max())
        history = history[~history["request_hash"].isin(set(keys["request_hash"].dropna()))]  # not the requests being scored
        return merge_history(clean, member, history, self.window_days)

    def record(self, clean: pd.DataFrame, raw: pd.DataFrame | None, tenant_id: str) -> int:
        """Store the lines' (member, service, date, request) and drop the tenant's rows past the retention.

        Returns the rows offered (duplicates are skipped by the database); lines older than the retention are not offered.
        """
        if len(clean) == 0 or "event_dt" not in clean:
            return 0
        keys = self.keys(clean, raw, tenant_id)
        frame = pd.DataFrame({
            "member_key": keys["member_key"], "key_source": keys["member_key_source"],
            "service_key": clean["service_key"].astype(object), "event_dt": clean["event_dt"], "request_hash": keys["request_hash"],
        }).dropna(subset=["member_key", "service_key", "event_dt", "request_hash"])
        if frame.empty:
            return 0
        now = datetime.now(UTC)
        cutoff = (now - timedelta(days=self.keep_days)).date() if self.keep_days > 0 else None
        frame["event_date"] = frame["event_dt"].dt.date
        if cutoff is not None:  # older than the retention: it could never count for a new request
            frame = frame[frame["event_date"] >= cutoff]
        frame["service_key"] = frame["service_key"].astype(str).str.slice(0, 300)
        frame = frame.drop_duplicates(["member_key", "service_key", "event_date", "request_hash"])
        rows = [{"tenant_id": tenant_id, "member_key": r.member_key, "key_source": r.key_source, "service_key": r.service_key,
                 "event_date": r.event_date, "request_hash": r.request_hash, "created_at": now}
                for r in frame.itertuples(index=False)]
        with self.sessions() as db:
            insert = _insert_ignoring_duplicates(db)
            for part in _chunks(rows, 5_000):
                db.execute(insert, part)
            if cutoff is not None:
                db.execute(delete(MemberEvent).where(MemberEvent.tenant_id == tenant_id, MemberEvent.event_date < cutoff))
            db.commit()
        return len(rows)

    def forget(self, tenant_id: str) -> int:
        """Delete the tenant's whole history (an admin action, e.g. at the end of a contract)."""
        with self.sessions() as db:
            count = db.scalar(select(func.count()).select_from(MemberEvent).where(MemberEvent.tenant_id == tenant_id)) or 0
            db.execute(delete(MemberEvent).where(MemberEvent.tenant_id == tenant_id))
            db.commit()
        return int(count)


def member_history(settings, sessions: sessionmaker[Session]) -> MemberHistory | None:
    """The store the API and the worker score with; None when the deployment keeps no history (member_history_days 0)."""
    if settings.member_history_days <= 0:
        return None
    return MemberHistory(sessions, secret_value(settings.hash_secret), settings.member_history_days)


def _insert_ignoring_duplicates(db: Session):
    if db.get_bind().dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        return pg_insert(MemberEvent).on_conflict_do_nothing(constraint="uq_member_event")
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert

    return sqlite_insert(MemberEvent).on_conflict_do_nothing()
