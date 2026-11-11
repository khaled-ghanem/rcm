"""Purging one organization (rcm.platform.privacy.purge): every table the deployment's database holds gets a row of two
synthetic tenants, and only one tenant's rows and files go; the dry run changes nothing; the demo, the platform and an
unknown tenant are refused; the output is counts only."""

import json
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import Boolean, Date, DateTime, Float, Integer, LargeBinary, Numeric, func, select
from sqlalchemy.types import TypeDecorator

import rcm.db.session  # noqa: F401  (every product table on Base)
from rcm.db.models import AuditLog, Base
from rcm.db.session import create_schema, make_engine, make_session_factory
from rcm.platform.operations.models import BackupRun
from rcm.platform.privacy import purge as purging
from rcm.platform.privacy.models import DataPolicy
from rcm.platform.privacy.subjects import tables

A, B = "hospital-a", "hospital-b"


def value(column, tenant):
    kind = column.type.impl if isinstance(column.type, TypeDecorator) else column.type
    if isinstance(kind, Boolean):
        return False
    if isinstance(kind, Integer):
        return 1
    if isinstance(kind, Float | Numeric):
        return 1.0
    if isinstance(kind, DateTime):
        return datetime.now(UTC)
    if isinstance(kind, Date):
        return date.today()
    if isinstance(kind, LargeBinary):
        return b"synthetic"
    try:
        python = column.type.python_type
    except NotImplementedError:
        python = str
    if python in (dict, list):
        return python()
    length = getattr(kind, "length", None) or 60
    return f"{tenant[-1]}{uuid.uuid4().hex}"[:length]


def fill(db, tenant):
    """One row of `tenant` in every table that holds tenant data, parents first, foreign keys to its own rows."""
    here = tables(db)
    made: dict[str, dict] = {}
    for table in Base.metadata.sorted_tables:
        if table.name not in here or table.name.startswith("control_") or purging.owned(table, tenant, here) is None:
            continue
        row = {}
        for column in table.columns:
            if table.name == "tenants" and column.name == "id":
                row[column.name] = tenant
            elif column.name == "tenant_id":
                row[column.name] = tenant
            elif column.foreign_keys:
                fk = next(iter(column.foreign_keys))
                parent = made.get(fk.column.table.name)
                if parent is not None:
                    row[column.name] = parent[fk.column.name]
                elif not column.nullable:
                    row[column.name] = value(column, tenant)
            elif column.primary_key and isinstance(column.type, Integer):
                continue
            elif not column.nullable or column.primary_key:
                row[column.name] = value(column, tenant)
        done = db.execute(table.insert().values(**row))
        for column, key in zip(table.primary_key.columns, done.inserted_primary_key or (), strict=False):
            row[column.name] = key
        made[table.name] = row
    return made


def counts(sessions, tenant):
    with sessions() as db:
        here = tables(db)
        return {t.name: db.scalar(select(func.count()).select_from(t).where(c)) for t, c in purging.plan(db, tenant)
                if t.name in here}


@pytest.fixture(params=[None, "recovery", "insights", "prior_auth", "claims", "documentation"])
def deployment(request, platform_settings, tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'purge.db'}")
    create_schema(engine, profile=request.param)
    sessions = make_session_factory(engine)
    with sessions.begin() as db:
        fill(db, A)
        fill(db, B)
    settings = platform_settings.model_copy(update={"platform_tenant": "teriaq", "demo_tenant": "sandbox",
                                                     "registry_dir": tmp_path / "registry"})
    yield settings, sessions, request.param
    engine.dispose()


class Store:
    def __init__(self):
        self.deleted = []

    def delete(self, key):
        self.deleted.append(key)


def files(settings, tenant, batch_ids):
    work = settings.data_dir / "batches"
    work.mkdir(parents=True, exist_ok=True)
    made = []
    for batch_id in batch_ids:
        for suffix in (".input.xlsx", "_result.xlsx", "_summary.json"):
            (work / f"{batch_id}{suffix}").write_bytes(b"synthetic")
            made.append(work / f"{batch_id}{suffix}")
    history = settings.data_dir / "tenants" / tenant / "history"
    history.mkdir(parents=True)
    (history / "h.csv").write_bytes(b"synthetic")
    model = settings.registry_dir / "tenants" / tenant
    model.mkdir(parents=True)
    (model / "model.txt").write_bytes(b"synthetic")
    return made + [history / "h.csv", model / "model.txt"]


def test_the_purge_removes_exactly_one_tenants_rows_and_files(deployment):
    settings, sessions, profile = deployment
    a_before, b_before = counts(sessions, A), counts(sessions, B)
    assert a_before and all(n >= 1 for n in a_before.values()), [t for t, n in a_before.items() if not n]
    assert b_before == a_before
    with sessions() as db:
        batches = {t: [r for r in db.scalars(select(Base.metadata.tables["batches"].c.id).where(
            Base.metadata.tables["batches"].c.tenant_id == t))] if "batches" in tables(db) else [] for t in (A, B)}
    a_files, b_files = files(settings, A, batches[A]), files(settings, B, batches[B])
    store = Store()
    receipt = purging.purge(settings, sessions, A, dry_run=False, store=store)
    assert counts(sessions, A) == {name: 0 for name in a_before}
    assert counts(sessions, B) == b_before
    assert receipt["tables"] == a_before and receipt["rows"] == sum(a_before.values()) and receipt["dry_run"] is False
    assert not any(p.exists() for p in a_files) and all(p.exists() for p in b_files)
    assert receipt["files"]["failed"] == 0 and receipt["files"]["removed"] == receipt["files"]["found"] >= len(a_files)
    assert all(A in key or key.startswith("papers/") for key in store.deleted)
    with sessions() as db:
        entry = db.scalar(select(AuditLog).where(AuditLog.action == "organization_purged"))
        assert entry.tenant_id == "teriaq" and entry.object_id == A and entry.detail["rows"] == sum(a_before.values())
    # the receipt holds names and counts only: no value of any row
    text = json.dumps(receipt)
    assert set(receipt) == {"kind", "tenant", "dry_run", "tables", "rows", "files", "backups"}
    assert "synthetic" not in text and "a" + "0" * 3 not in text


def test_the_dry_run_counts_and_changes_nothing(deployment, tmp_path):
    settings, sessions, _ = deployment
    before = counts(sessions, A)
    history = settings.data_dir / "tenants" / A / "history"
    history.mkdir(parents=True)
    (history / "h.csv").write_bytes(b"synthetic")
    receipt = purging.purge(settings, sessions, A, dry_run=True, store=Store())
    assert receipt["dry_run"] is True and receipt["tables"] == before and receipt["files"]["removed"] == 0
    assert counts(sessions, A) == before and (history / "h.csv").exists()
    with sessions() as db:
        assert db.scalar(select(AuditLog).where(AuditLog.action == "organization_purged")) is None


def test_the_demo_platform_unknown_and_held_tenants_are_refused(platform_settings, tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'refusals.db'}")
    create_schema(engine)
    sessions = make_session_factory(engine)
    settings = platform_settings.model_copy(update={"platform_tenant": "teriaq", "demo_tenant": "sandbox"})
    with sessions.begin() as db:
        for tenant in ("teriaq", "sandbox", "held", "kept"):
            fill(db, tenant)
        db.query(DataPolicy).filter(DataPolicy.tenant_id == "kept").delete()
        db.query(DataPolicy).filter(DataPolicy.tenant_id == "held").update({"legal_hold": True})
    for tenant, reason in (("teriaq", "platform"), ("sandbox", "demo"), ("nobody-here", "does not know"),
                           ("held", "retention hold"), ("Bad Name", "not a tenant id"), ("a", "not a tenant id")):
        before = counts(sessions, tenant) if reason != "not a tenant id" else None
        with pytest.raises(purging.Refused, match=reason):
            purging.purge(settings, sessions, tenant, dry_run=False, store=Store())
        if before is not None:
            assert counts(sessions, tenant) == before
    engine.dispose()


def test_the_receipt_lists_the_backups_that_still_hold_the_tenant(platform_settings, tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'backups.db'}")
    create_schema(engine)
    sessions = make_session_factory(engine)
    settings = platform_settings.model_copy(update={"platform_tenant": "teriaq", "backup_keep_days": 14})
    now = datetime.now(UTC)
    with sessions.begin() as db:
        fill(db, A)
        db.add(BackupRun(state="completed", artifact_name="backup-new.bin", finished_at=now - timedelta(days=2)))
        db.add(BackupRun(state="completed", artifact_name="backup-gone.bin", finished_at=now - timedelta(days=20)))
        db.add(BackupRun(state="failed", artifact_name="backup-failed.bin", finished_at=now))
    receipt = purging.purge(settings, sessions, A, dry_run=False, store=Store())
    assert receipt["backups"] == [{"name": "backup-new.bin", "made": (now - timedelta(days=2)).date().isoformat(),
                                   "ages_out": (now + timedelta(days=12)).date().isoformat()}]
    engine.dispose()


def test_the_command_line_needs_the_tenant_twice_and_prints_counts(monkeypatch, capsys):
    assert purging.main(["--tenant", A, "--confirm", B]) == 2
    assert "repeat the tenant id" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        purging.main(["--tenant", A])  # one of --dry-run and --confirm
