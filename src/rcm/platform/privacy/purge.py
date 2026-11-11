"""Purge one organization from this deployment: every row of its tenant, its files, and a count of what went.

For a prospect once the free Denial X-ray is delivered, or an organization's PDPL request (MASTER_PLAN.md, step C.6).
Run inside the deployment's API container; Control runs it through `teriaq-action purge-org` and keeps the receipt:

    python -m rcm.platform.privacy.purge --tenant <id> --dry-run
    python -m rcm.platform.privacy.purge --tenant <id> --confirm <id again>

Every table this database holds is covered (a single-service database holds only the kernel's and its profile's,
rcm.db.session.PROFILE_TABLES): a row is the tenant's when its `tenant_id` is the tenant, when it is the `tenants` row
itself, or when it belongs through a foreign key to such a row (claim items, card versions, contract clauses). Rows are
deleted children first, all in one transaction. Then the tenant's files go: its batch files and history uploads under
the data folder (and their S3 copies, as rcm.batch.storage.remove_file does; the kernel may not import rcm.batch), its
own trained models, and its papers, dictated audio and privacy exports in the file store. A file that cannot be removed
is counted, never hidden.

It refuses the demo tenant, the platform tenant, a tenant this database does not know, and an organization under a
retention hold. The output is counts only: per table, files found, removed and failed, and the encrypted backups that
still hold the tenant with the day each ages out. Backups are never edited; they age out on their own.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import Table, delete, func, select
from sqlalchemy.sql.elements import ColumnElement

from rcm.config.settings import secret_value
from rcm.db.models import AuditLog, Base, Batch, Tenant
from rcm.platform.operations.models import BackupRun
from rcm.platform.privacy.models import DataPolicy, PrivacyRequest
from rcm.platform.privacy.subjects import tables

TENANT = re.compile(r"^[a-z0-9][a-z0-9_-]{1,62}[a-z0-9]$")


class Refused(Exception):
    """A purge that must not run; the message names the reason, never data."""


def owned(table: Table, tenant: str, here: set[str], seen: frozenset[str] = frozenset()) -> ColumnElement[bool] | None:
    """The condition that picks the tenant's rows of `table`, or None when the table holds no tenant data."""
    if table.name == "tenants":
        return table.c.id == tenant
    if "tenant_id" in table.c:
        return table.c.tenant_id == tenant
    for fk in sorted(table.foreign_keys, key=lambda f: f.parent.name):
        parent = fk.column.table
        if parent.name in seen or parent.name not in here:
            continue
        condition = owned(parent, tenant, here, seen | {table.name})
        if condition is not None:
            return fk.parent.in_(select(fk.column).where(condition))
    return None


def plan(db, tenant: str) -> list[tuple[Table, ColumnElement[bool]]]:
    """The tenant's tables of this database, children before parents (the reverse of the dependency order)."""
    import rcm.db.session  # noqa: F401  (registers every product table on Base)

    here = tables(db)
    out = []
    for table in reversed(Base.metadata.sorted_tables):
        if table.name in here and not table.name.startswith("control_"):
            condition = owned(table, tenant, here)
            if condition is not None:
                out.append((table, condition))
    return out


def _files(db, settings, tenant: str, here: set[str]) -> tuple[list[Path], list[str]]:
    """The tenant's files on disk (batch files, history uploads, its own models) and keys in the file store."""
    paths: list[Path] = []
    work = Path(settings.data_dir) / "batches"
    if "batches" in here:
        for batch_id in db.scalars(select(Batch.id).where(Batch.tenant_id == tenant)):
            paths += sorted(work.glob(f"{batch_id}*"))
    for folder in (Path(settings.data_dir) / "tenants" / tenant, Path(settings.registry_dir) / "tenants" / tenant):
        if folder.is_dir():
            paths += sorted(p for p in folder.rglob("*") if p.is_file())
    keys: list[str] = []
    from rcm.platform.privacy.subjects import file_keys

    if "claim_documents" in here:
        from rcm.db.world_models import ClaimDocument

        documents = list(db.scalars(select(ClaimDocument).where(ClaimDocument.tenant_id == tenant)))
        keys += file_keys({"claim_documents": documents}, tenant)
    if "clinical_dictation_encounters" in here:
        from rcm.db.dictation_models import ClinicalDictationEncounter

        keys += [k for k in db.scalars(select(ClinicalDictationEncounter.audio_s3_key).where(
            ClinicalDictationEncounter.tenant_id == tenant, ClinicalDictationEncounter.audio_s3_key.is_not(None)))]
    if "privacy_requests" in here:
        keys += [k for k in db.scalars(select(PrivacyRequest.export_key).where(
            PrivacyRequest.tenant_id == tenant, PrivacyRequest.export_key.is_not(None)))]
    return paths, sorted(set(keys))


def _remove(path: Path) -> None:
    """A local file and its S3 copy, the way rcm.batch.storage.remove_file removes them."""
    from rcm.services.s3_storage import mirror, mirror_key

    path.unlink(missing_ok=True)
    store, key = mirror(), mirror_key(path)
    if store is not None and key is not None:
        store.delete(key)


def _backups(db, settings, here: set[str]) -> list[dict]:
    """The encrypted backups made by this deployment that still hold the tenant, and the day each ages out."""
    if "operations_backups" not in here:
        return []
    keep = timedelta(days=settings.backup_keep_days)
    rows = db.scalars(select(BackupRun).where(BackupRun.state == "completed", BackupRun.finished_at.is_not(None))
                      .order_by(BackupRun.finished_at.desc()))
    out = []
    for row in rows:
        made = row.finished_at if row.finished_at.tzinfo else row.finished_at.replace(tzinfo=UTC)
        if made + keep > datetime.now(UTC):
            out.append({"name": row.artifact_name or row.id, "made": made.date().isoformat(),
                        "ages_out": (made + keep).date().isoformat()})
    return out


def check(db, settings, tenant: str) -> None:
    if not TENANT.fullmatch(tenant):
        raise Refused("not a tenant id")
    if tenant in {settings.platform_tenant, settings.demo_tenant} or tenant in {"sandbox", "teriaq", "teriaq-control"}:
        raise Refused("the platform and demo tenants are never purged")
    if db.get(Tenant, tenant) is None:
        raise Refused("this deployment does not know that tenant")
    policy = db.get(DataPolicy, tenant) if "organization_data_policies" in tables(db) else None
    if policy is not None and (policy.legal_hold or (policy.preserve_until and policy.preserve_until >= datetime.now(UTC).date())):
        raise Refused("the organization is under a retention hold")


def purge(settings, sessions, tenant: str, *, dry_run: bool, store=None) -> dict:
    """Count (dry run) or delete the tenant's rows and files; counts only."""
    with sessions.begin() as db:
        check(db, settings, tenant)
        here = tables(db)
        steps = plan(db, tenant)
        counts = {t.name: db.scalar(select(func.count()).select_from(t).where(c)) or 0 for t, c in steps}
        paths, keys = _files(db, settings, tenant, here)
        backups = _backups(db, settings, here)
        if not dry_run:
            for table, condition in steps:  # children first
                db.execute(delete(table).where(condition))
            db.add(AuditLog(tenant_id=settings.platform_tenant, user_id="purge", action="organization_purged",
                            object_type="tenant", object_id=tenant,
                            detail={"tables": sum(1 for n in counts.values() if n), "rows": sum(counts.values()),
                                    "files": len(paths) + len(keys)}))
    removed = failed = 0
    if not dry_run:
        for path in paths:
            try:
                _remove(path)
                removed += 1
            except Exception:  # counted; the receipt says how many are left to remove by hand
                failed += 1
        for folder in (Path(settings.data_dir) / "tenants" / tenant, Path(settings.registry_dir) / "tenants" / tenant):
            shutil.rmtree(folder, ignore_errors=True)
        if keys:
            if store is None:
                from rcm.services.s3_storage import configure

                store = configure(settings)
            for key in keys:
                try:
                    store.delete(key)
                    removed += 1
                except Exception:
                    failed += 1
    return {"kind": "purge", "tenant": tenant, "dry_run": dry_run,
            "tables": {name: n for name, n in sorted(counts.items()) if n}, "rows": sum(counts.values()),
            "files": {"found": len(paths) + len(keys), "removed": removed, "failed": failed}, "backups": backups}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Purge one organization's data from this deployment (counts only)")
    parser.add_argument("--tenant", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="count what would go; change nothing")
    mode.add_argument("--confirm", metavar="TENANT", help="the tenant id again, to purge")
    args = parser.parse_args(argv)
    if args.confirm is not None and args.confirm != args.tenant:
        print("refused: --confirm must repeat the tenant id", file=sys.stderr)
        return 2
    from rcm.config import get_settings
    from rcm.db.session import make_engine, make_session_factory

    settings = get_settings()
    engine = make_engine(secret_value(settings.database_url))
    try:
        result = purge(settings, make_session_factory(engine), args.tenant, dry_run=args.dry_run)
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    finally:
        engine.dispose()
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
