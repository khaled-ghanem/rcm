from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from rcm.db import (
    dictation_models,  # noqa: F401  (registers the dictation tables)
    world_models,  # noqa: F401  (registers the knowledge-base and claims tables on Base)
)
from rcm.db.models import Base
from rcm.platform.metering import models as metering_models  # noqa: F401
from rcm.platform.operations import models as operations_models  # noqa: F401
from rcm.platform.privacy import models as privacy_models  # noqa: F401
from rcm.platform.workspaces import models as workspace_models  # noqa: F401

SQLITE_BUSY_MS = 15_000  # how long a writer waits for another one before "database is locked"


def make_engine(url: str) -> Engine:
    if url.startswith("sqlite") and (":memory:" in url or url.endswith("///")):
        return create_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    if url.startswith("sqlite"):
        database = make_url(url).database
        if database and not database.startswith("file:"):
            Path(database).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": SQLITE_BUSY_MS / 1000})
        event.listen(engine, "connect", _sqlite_pragmas)
        return engine
    return create_engine(url, pool_pre_ping=True)


def _sqlite_pragmas(dbapi_connection, _record) -> None:
    """A file database shared by the API's threads, the background tasks and the worker: write-ahead logging lets
    readers go on while one writes, and a busy timeout makes a second writer wait instead of failing at once."""
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute(f"PRAGMA busy_timeout={SQLITE_BUSY_MS}")
        cursor.execute("PRAGMA synchronous=NORMAL")  # safe with WAL; a power cut loses at most the last commits
    finally:
        cursor.close()


# Columns added after the first release: (table, column, definition). `create_all` never alters an existing table, so a
# database made by an older version gets them here. Idempotent; the alembic revisions do the same for managed databases.
ADDED_COLUMNS = (
    ("claim_decisions", "received_on", "DATE"),
    ("recovery_packages", "version", "INTEGER NOT NULL DEFAULT 1"),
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
    ("user_accounts", "payers", "JSON"),
    ("claims", "identifiers", "JSON"),
    ("claim_items", "details", "JSON"),
    ("user_accounts", "departments", "JSON"),
    ("scored_lines", "member_key", "VARCHAR(64)"),
    ("api_keys", "services", "JSON"),
    ("api_keys", "expires_at", "TIMESTAMP WITH TIME ZONE"),
    ("api_keys", "provider_id", "VARCHAR(100)"),
)


# Indexes added after the first release for the queries every page runs (tenant first, then what it filters or sorts
# on): (name, table, columns). `create_all` adds them to new tables; older databases get them here and in alembic 0025.
ADDED_INDEXES = (
    ("ix_scored_lines_tenant_member", "scored_lines", ("tenant_id", "member_key")),
    ("ix_recovery_packages_tenant_claim", "recovery_packages", ("tenant_id", "claim_ref", "status")),
    ("ix_recovery_resolutions_tenant_claim", "recovery_resolutions", ("tenant_id", "claim_ref", "item_seq")),
    ("ix_claims_tenant_payer", "claims", ("tenant_id", "payer")),
    ("ix_batches_tenant_kind", "batches", ("tenant_id", "kind", "status")),
    ("ix_audit_log_tenant_time", "audit_log", ("tenant_id", "created_at")),
    ("ix_dictation_tenant_time", "clinical_dictation_encounters", ("tenant_id", "created_at")),
)


def create_schema(engine: Engine, *, scope: str = "product") -> None:
    identity = {"tenants", "user_accounts", "auth_grants", "audit_log", "sites", "sso_connections", "sso_logins",
                "invitations", "support_sessions", "platform_settings", "operations_backups", "runtime_request_metrics"}
    if scope == "control":
        tables = [t for t in Base.metadata.sorted_tables if t.name in identity or t.name.startswith("control_")]
    elif scope == "product":
        tables = [t for t in Base.metadata.sorted_tables if not t.name.startswith("control_")]
    else:
        raise ValueError("Unknown database schema scope")
    Base.metadata.create_all(engine, tables=tables)
    names = {t.name for t in tables}
    existing = {t: {c["name"] for c in inspect(engine).get_columns(t)}
                for t in {t for t, _, _ in ADDED_COLUMNS} if t in names}
    with engine.begin() as conn:
        for table, column, definition in ADDED_COLUMNS:
            if table in names and column not in existing[table]:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {definition}"))
        for name, table, columns in ADDED_INDEXES:
            if table in names:
                conn.execute(text(f"CREATE INDEX IF NOT EXISTS {name} ON {table} ({', '.join(columns)})"))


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
