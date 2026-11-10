"""The public site's page views, counted without cookies or personal data (docs/OPERATIONS.md).

The site sends one small beacon per page it shows: the page's path and where the visitor came from (the campaign's
utm_source, else the referring site's host). Only daily totals per (day, path, source) are kept, in the booking
service's own database. No address, browser, identifier or full referring address is stored, so nothing here can
follow a person, and no consent banner is needed for it.

    python -m rcm.booking.visits [--days 30]

prints the totals by source and by page, with the meetings booked over the same days.
"""

from __future__ import annotations

import argparse
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from rcm.booking.store import CONFIRMED, PAID, Booking, SiteVisit, open_store
from rcm.config.settings import secret_value

LONG_ID = re.compile(r"^[0-9A-Za-z_-]{16,}$")  # a booking id in /book/return/<id>: counted as one page
PATH_CHARS = re.compile(r"^[/A-Za-z0-9:_.\-]*$")
NOT_HOST = re.compile(r"[^a-z0-9.\-]")
MAX_PATH, MAX_SOURCE = 120, 60


def clean_path(raw: str | None) -> str | None:
    """The page without its query, fragment or ids ('/book/return/<id>' -> '/book/return/:id'); None if not a path."""
    path = (raw or "").split("?", 1)[0].split("#", 1)[0].strip()
    if not path.startswith("/") or "//" in path:
        return None
    parts = [":id" if LONG_ID.match(p) else p for p in path.split("/")[1:6]]
    clean = "/" + "/".join(parts)
    return clean[:MAX_PATH] if PATH_CHARS.match(clean) else None


def clean_source(raw: str | None) -> str:
    """A campaign's name or a site's host, lower case and without 'www.'; nothing = 'direct'."""
    value = NOT_HOST.sub("", (raw or "").strip().lower().removeprefix("www."))[:MAX_SOURCE]
    return value or "direct"


def record(sessions: sessionmaker[Session], path: str, source: str, today: date | None = None) -> None:
    """One more view of `path` from `source` today (UTC)."""
    day = (today or datetime.now(UTC).date()).isoformat()
    for _ in range(2):  # two first views at once: one inserts, the other adds to it
        with sessions() as db:
            row = db.get(SiteVisit, (day, path, source))
            if row is None:
                db.add(SiteVisit(day=day, path=path, source=source, count=1))
            else:
                row.count += 1
            try:
                db.commit()
                return
            except IntegrityError:
                db.rollback()


def report(sessions: sessionmaker[Session], days: int = 30, today: date | None = None) -> dict:
    """Views by source and by page over the last `days` days, and the meetings booked in them."""
    first = (today or datetime.now(UTC).date()) - timedelta(days=days - 1)
    since = first.isoformat()
    with sessions() as db:
        def totals(column) -> list[tuple[str, int]]:
            rows = db.execute(select(column, func.sum(SiteVisit.count)).where(SiteVisit.day >= since)
                              .group_by(column).order_by(func.sum(SiteVisit.count).desc())).all()
            return [(name, int(n)) for name, n in rows]

        booked = db.scalar(select(func.count()).select_from(Booking).where(
            Booking.status.in_([CONFIRMED, PAID]),
            Booking.created_at >= datetime(first.year, first.month, first.day, tzinfo=UTC))) or 0
        by_source, by_page = totals(SiteVisit.source), totals(SiteVisit.path)
    return {"since": since, "views": sum(n for _, n in by_source), "booked": int(booked),
            "by_source": by_source, "by_page": by_page}


def main(argv: list[str] | None = None) -> int:
    from rcm.config import get_settings

    ap = argparse.ArgumentParser(description="The public site's page views and the meetings booked")
    ap.add_argument("--days", type=int, default=30)
    args = ap.parse_args(argv)
    settings = get_settings()
    result = report(open_store(secret_value(settings.booking_database_url), Path(settings.data_dir)), max(1, args.days))
    print(f"since {result['since']}: {result['views']} page views, {result['booked']} meetings booked")
    for title, rows in (("by source", result["by_source"]), ("by page", result["by_page"])):
        print(f"\n{title}:")
        for name, n in rows:
            print(f"  {n:>7}  {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
