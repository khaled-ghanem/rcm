"""The bookings, in a small database of their own (SQLite by default, data/booking/booking.db): the booking service
runs apart from the platform and never opens the platform's database.

A row holds a prospect's business contact (name, work e-mail, organization) and the payment and calendar ids; never
patient data. Times are stored in UTC.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import DateTime, Index, Integer, String, Text, create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool

HELD, PAID, CONFIRMED, RELEASED = "held", "paid", "confirmed", "released"
PAYPAL, PAYMOB = "paypal", "paymob"
# columns added after the first release: create_all never alters a table, so older databases get them here
ADDED_COLUMNS = (("provider", "VARCHAR(16)"), ("checkout", "VARCHAR(200)"))


class Base(DeclarativeBase):
    pass


def utc(moment: datetime | None) -> datetime | None:
    """SQLite gives naive datetimes back: they are UTC."""
    if moment is None:
        return None
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def now_utc() -> datetime:
    return datetime.now(UTC)


class Booking(Base):
    __tablename__ = "bookings"
    __table_args__ = (Index("ix_bookings_status_start", "status", "start_at"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    # held (kept while the visitor pays) -> paid (money taken, the calendar not yet written) -> confirmed; released
    status: Mapped[str] = mapped_column(String(16), default=HELD)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    hold_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(200))
    organization: Mapped[str] = mapped_column(String(160))
    role: Mapped[str] = mapped_column(String(120), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    lang: Mapped[str] = mapped_column(String(2), default="ar")
    visitor_tz: Mapped[str] = mapped_column(String(64), default="")
    fee: Mapped[str | None] = mapped_column(String(16), nullable=True)  # "50.00"; None = free
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    provider: Mapped[str | None] = mapped_column(String(16), nullable=True)  # paypal | paymob; None = free
    order_id: Mapped[str | None] = mapped_column(String(64), nullable=True)  # PayPal's order / Paymob's order id
    checkout: Mapped[str | None] = mapped_column(String(200), nullable=True)  # Paymob's client secret (its page)
    capture_id: Mapped[str | None] = mapped_column(String(64), nullable=True)  # PayPal's capture / Paymob's transaction
    capture_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    event_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    meet_url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    problem: Mapped[str | None] = mapped_column(String(64), nullable=True)  # what the owner must look at, if anything
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SiteVisit(Base):
    """The public site's page views per day, page and source: totals only, nothing about a person (rcm.booking.visits)."""

    __tablename__ = "site_visits"

    day: Mapped[str] = mapped_column(String(10), primary_key=True)  # YYYY-MM-DD, UTC
    path: Mapped[str] = mapped_column(String(120), primary_key=True)
    source: Mapped[str] = mapped_column(String(60), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0)


def open_store(url: str, data_dir: Path) -> sessionmaker[Session]:
    """Sessions of the booking database (made when missing). An empty url = SQLite under data_dir/booking."""
    if not url:
        folder = Path(data_dir) / "booking"
        folder.mkdir(parents=True, exist_ok=True)
        url = f"sqlite:///{folder / 'booking.db'}"
    if url.startswith("sqlite") and (":memory:" in url or url.rstrip("/") == "sqlite:"):  # one shared memory db
        engine = create_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    elif url.startswith("sqlite"):
        engine = create_engine(url, connect_args={"check_same_thread": False})
    else:
        engine = create_engine(url, pool_pre_ping=True)
    Base.metadata.create_all(engine)
    have = {c["name"] for c in inspect(engine).get_columns("bookings")}
    with engine.begin() as conn:
        for column, ddl in ADDED_COLUMNS:
            if column not in have:
                conn.execute(text(f"ALTER TABLE bookings ADD COLUMN {column} {ddl}"))
    return sessionmaker(engine, expire_on_commit=False)
