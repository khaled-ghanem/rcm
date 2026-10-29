from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from rcm.db import (
    dictation_models,  # noqa: F401  (registers the dictation tables)
    world_models,  # noqa: F401  (registers the knowledge-base and claims tables on Base)
)
from rcm.db.models import Base


def make_engine(url: str) -> Engine:
    if url.startswith("sqlite") and (":memory:" in url or url.endswith("///")):
        return create_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    if url.startswith("sqlite"):
        return create_engine(url, connect_args={"check_same_thread": False})
    return create_engine(url, pool_pre_ping=True)


# Columns added after the first release: (table, column, definition). `create_all` never alters an existing table, so a
# database made by an older version gets them here. Idempotent; the alembic revisions do the same for managed databases.
ADDED_COLUMNS = (
    ("batches", "lang", "VARCHAR(2) NOT NULL DEFAULT 'en'"),
    ("batches", "kind", "VARCHAR(16) NOT NULL DEFAULT 'audit'"),
    ("claim_items", "sbs_code", "VARCHAR(16)"),
    ("user_accounts", "email", "VARCHAR(200)"),
    ("user_accounts", "services", "JSON"),
    ("clinical_dictation_encounters", "claim_ref", "VARCHAR(64)"),
    ("user_accounts", "sites", "JSON"),
    ("api_keys", "site_id", "INTEGER"),
    ("audit_log", "detail", "JSON"),
    ("user_accounts", "mfa_secret", "TEXT"),
    ("user_accounts", "mfa_pending", "TEXT"),
    ("user_accounts", "mfa_last_step", "INTEGER"),
    ("user_accounts", "mfa_enabled_at", "TIMESTAMP WITH TIME ZONE"),
    ("user_accounts", "mfa_recovery", "JSON"),
    ("batches", "site_id", "INTEGER"),
    ("claims", "site_id", "INTEGER"),
    ("tenants", "kind", "VARCHAR(24) NOT NULL DEFAULT 'hospital'"),
    ("user_accounts", "service_roles", "JSON"),
    ("invitations", "service_roles", "JSON"),
    ("subscriptions", "sites_limit", "INTEGER"),
    ("subscriptions", "site_ids", "JSON"),
    ("subscriptions", "monthly_price", "FLOAT"),
    ("subscriptions", "billing", "VARCHAR(8)"),
)


def create_schema(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    existing = {t: {c["name"] for c in inspect(engine).get_columns(t)} for t in {t for t, _, _ in ADDED_COLUMNS}}
    with engine.begin() as conn:
        for table, column, definition in ADDED_COLUMNS:
            if column not in existing[table]:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {definition}"))


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)


def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
