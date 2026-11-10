"""Authenticated encrypted SQLite and file snapshots, with restore confined to a fresh isolated directory.

Archives use streaming AES-256-GCM, a random nonce and authenticated header. SQL is copied with SQLite's online
backup API. Associated local and configured object-store files are included and hashed inside the encrypted manifest.
Key material never enters the archive or a log. Restoring storage is recorded separately from application acceptance.
"""

from __future__ import annotations

import argparse
import base64
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import sys
import tarfile
import tempfile
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from sqlalchemy.engine import make_url

from rcm.config.settings import secret_value
from rcm.platform.metering.service import data_cipher
from rcm.platform.operations.models import BackupRun

MAGIC = b"TRQBKP2\n"
CHUNK = 1024 * 1024


class BackupError(RuntimeError):
    pass


def _keyring(keys: str) -> list[bytes]:
    parts = [base64.urlsafe_b64decode(k.strip()) for k in keys.split(",") if k.strip()]
    if not parts or any(len(k) != 32 for k in parts):
        raise BackupError("backup_key_required")
    return parts


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_name(name: str) -> str:
    path = PurePosixPath(name)
    if not name or path.is_absolute() or ".." in path.parts or "\\" in name or "\x00" in name:
        raise BackupError("unsafe_archive_path")
    return str(path)


class EncryptedWriter(io.RawIOBase):
    def __init__(self, handle, key: bytes):
        header = MAGIC + hashlib.sha256(key).digest()[:8] + os.urandom(12)
        handle.write(header)
        self.handle = handle
        self.encryptor = Cipher(algorithms.AES(key), modes.GCM(header[-12:])).encryptor()
        self.encryptor.authenticate_additional_data(header)

    def write(self, content) -> int:
        self.handle.write(self.encryptor.update(content))
        return len(content)

    def writable(self) -> bool:
        return True

    def finish(self):
        self.handle.write(self.encryptor.finalize())
        self.handle.write(self.encryptor.tag)
        self.handle.flush()
        os.fsync(self.handle.fileno())


class HashedReader(io.RawIOBase):
    def __init__(self, handle):
        self.handle, self.digest = handle, hashlib.sha256()

    def read(self, size: int = -1) -> bytes:
        block = self.handle.read(size)
        self.digest.update(block)
        return block


def _copy_database(source: Path, target: Path) -> dict:
    with sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True) as src, sqlite3.connect(target) as dst:
        src.backup(dst)
        if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise BackupError("database_integrity")
        names = {r[0] for r in dst.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        counts = {name: dst.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0] for name in (
            "claims", "claim_documents", "recovery_packages", "user_accounts", "api_usage_operations",
            "control_invoices", "control_payments") if name in names}
    os.chmod(target, 0o600)
    return counts


def create_backup(settings, sessions, store=None) -> dict:
    url = make_url(secret_value(settings.database_url))
    if not url.drivername.startswith("sqlite") or not url.database or url.database == ":memory:":
        raise BackupError("sqlite_file_required")
    key = _keyring(secret_value(settings.data_key))[0]
    source = Path(url.database).resolve()
    if not source.is_file():
        raise BackupError("database_missing")
    root, destination = settings.data_dir.resolve(), settings.backup_dir.resolve()
    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(destination, 0o700)
    with (destination / ".backup.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise BackupError("backup_already_running") from None
        with sessions.begin() as db:
            # Holding the filesystem lock proves an earlier running row has no live backup writer.
            from sqlalchemy import update

            db.execute(update(BackupRun).where(BackupRun.state == "running").values(
                state="failed", error_code="interrupted", finished_at=datetime.now(UTC)))
            run = BackupRun()
            db.add(run)
            db.flush()
            run_id = run.id
        filename = f"teriaq-{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{run_id}.tqb"
        output, temporary = destination / filename, destination / (filename + ".part")
        with sessions.begin() as db:
            db.get(BackupRun, run_id).artifact_name = filename
        try:
            with tempfile.TemporaryDirectory(prefix=".backup-", dir=destination) as staging_name:
                staging = Path(staging_name)
                counts = _copy_database(source, staging / "snapshot.db")
                manifest: dict = {"version": 2, "run_id": run_id, "created_at": datetime.now(UTC).isoformat(),
                                  "counts": counts, "files": {}, "source_store": getattr(store, "kind", "local")}
                excluded = [destination, source, Path(str(source) + "-wal"), Path(str(source) + "-shm")]
                if settings.backup_replica_dir:
                    excluded.append(settings.backup_replica_dir.resolve())
                with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
                    writer = EncryptedWriter(handle, key)
                    with tarfile.open(fileobj=writer, mode="w|gz") as archive:
                        def add(path: Path, name: str):
                            name = safe_name(name)
                            if name in manifest["files"]:
                                return
                            if path.is_symlink() or not path.is_file():
                                raise BackupError("unsafe_source_file")
                            before = path.stat()
                            info = archive.gettarinfo(str(path), arcname=name)
                            info.mode, info.uid, info.gid, info.uname, info.gname = 0o600, 0, 0, "", ""
                            with path.open("rb") as content:
                                reader = HashedReader(content)
                                archive.addfile(info, reader)
                            if before.st_size != path.stat().st_size or before.st_mtime_ns != path.stat().st_mtime_ns:
                                raise BackupError("file_changed_during_backup")
                            manifest["files"][name] = {"sha256": reader.digest.hexdigest(), "size": before.st_size}

                        add(staging / "snapshot.db", "db/rcm.db")
                        for path in sorted(root.rglob("*")):
                            resolved = path.resolve()
                            if not path.is_file() or any(resolved == p or p in resolved.parents for p in excluded):
                                continue
                            if path.name in {".teriaq-backup.json", ".backup.lock"} or path.name.endswith(("-wal", "-shm", ".part")):
                                continue
                            relative = path.relative_to(root).as_posix()
                            if relative == "db/rcm.db":
                                continue
                            with path.open("rb") as probe:
                                is_database = probe.read(16) == b"SQLite format 3\x00"
                            if is_database:
                                copy = staging / f"extra-{uuid.uuid4().hex}.db"
                                _copy_database(path, copy)
                                add(copy, relative)
                            else:
                                add(path, relative)
                        if store is not None and store.kind != "local":
                            for object_key in store.keys(""):
                                name = safe_name(object_key)
                                if name in manifest["files"]:
                                    continue
                                if name == ".teriaq-backup.json" or name.endswith(".tqb"):
                                    raise BackupError("backup_store_namespace")
                                local = staging / "remote-object"
                                store.download_file(object_key, local)
                                os.chmod(local, 0o600)
                                add(local, name)
                                local.unlink()
                        encoded = json.dumps(manifest, sort_keys=True).encode()
                        info = tarfile.TarInfo(".teriaq-backup.json")
                        info.size, info.mode = len(encoded), 0o600
                        archive.addfile(info, io.BytesIO(encoded))
                    writer.finish()
                temporary.replace(output)
            copies = 0
            if settings.backup_replica_dir:
                replica = settings.backup_replica_dir.resolve()
                if replica == destination or destination in replica.parents or replica in destination.parents:
                    raise BackupError("replica_directory_must_be_separate")
                replica.mkdir(parents=True, exist_ok=True, mode=0o700)
                replica_file = replica / filename
                shutil.copyfile(output, replica_file)
                os.chmod(replica_file, 0o600)
                if sha256(replica_file) != sha256(output):
                    raise BackupError("replica_checksum")
                copies = 1
            result = {"state": "completed", "id": run_id, "artifact_name": filename, "sha256": sha256(output),
                      "size_bytes": output.stat().st_size, "replica_copies": copies,
                      "checks": {"sqlite_integrity": True, "files": len(manifest["files"]), "counts": counts,
                                 "source_store": manifest["source_store"], "verification": "snapshot_created"}}
            with sessions.begin() as db:
                run = db.get(BackupRun, run_id)
                for field, value in result.items():
                    if field != "id":
                        setattr(run, field, value)
                run.finished_at = datetime.now(UTC)
            return result
        except Exception as exc:
            temporary.unlink(missing_ok=True)
            with sessions.begin() as db:
                run = db.get(BackupRun, run_id)
                run.state, run.error_code, run.finished_at = "failed", type(exc).__name__, datetime.now(UTC)
            raise


def restore_backup(artifact: Path, target: Path, keys: str) -> dict:
    artifact, target = artifact.resolve(), target.resolve()
    if target.exists():
        raise BackupError("restore_requires_new_directory")
    keyring = _keyring(keys)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(prefix=".restore-", dir=target.parent) as staging_name:
        staging = Path(staging_name)
        compressed = staging / "authenticated.tar.gz"
        with artifact.open("rb") as source:
            header = source.read(len(MAGIC) + 20)
            if len(header) != len(MAGIC) + 20 or not header.startswith(MAGIC):
                raise BackupError("backup_format")
            key = next((k for k in keyring if hashlib.sha256(k).digest()[:8] == header[len(MAGIC):len(MAGIC) + 8]), None)
            if key is None:
                raise BackupError("backup_key_mismatch")
            source.seek(-16, os.SEEK_END)
            decryptor = Cipher(algorithms.AES(key), modes.GCM(header[-12:], source.read(16))).decryptor()
            decryptor.authenticate_additional_data(header)
            remaining = artifact.stat().st_size - len(header) - 16
            if remaining < 0:
                raise BackupError("backup_format")
            source.seek(len(header))
            with os.fdopen(os.open(compressed, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as output:
                while remaining:
                    block = source.read(min(CHUNK, remaining))
                    if not block:
                        raise BackupError("backup_truncated")
                    remaining -= len(block)
                    output.write(decryptor.update(block))
                output.write(decryptor.finalize())
        # Authentication completes before any archive member is extracted.
        extracted = staging / "data"
        extracted.mkdir(mode=0o700)
        with tarfile.open(compressed, mode="r:gz") as archive:
            seen: set[str] = set()
            for info in archive:
                name = safe_name(info.name)
                if name in seen or not info.isfile():
                    raise BackupError("unsafe_archive_member")
                seen.add(name)
                restored_file = extracted / name
                restored_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                stream = archive.extractfile(info)
                if stream is None:
                    raise BackupError("archive_member_missing")
                with stream, os.fdopen(os.open(restored_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
                    shutil.copyfileobj(stream, handle, CHUNK)
        manifest = json.loads((extracted / ".teriaq-backup.json").read_text())
        if seen != set(manifest["files"]) | {".teriaq-backup.json"}:
            raise BackupError("archive_manifest")
        for name, expected in manifest["files"].items():
            path = extracted / safe_name(name)
            if path.stat().st_size != expected["size"] or sha256(path) != expected["sha256"]:
                raise BackupError("restored_file_checksum")
        with sqlite3.connect(extracted / "db/rcm.db") as db:
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise BackupError("restored_database_integrity")
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            decrypted = 0
            cipher = data_cipher(keys)
            assert cipher is not None
            for table, column in (("claims", "diagnoses"), ("claim_documents", "sections"), ("recovery_packages", "body")):
                if table not in tables:
                    continue
                row = db.execute(f'SELECT "{column}" FROM "{table}" WHERE "{column}" IS NOT NULL LIMIT 1').fetchone()
                if row:
                    value = json.loads(row[0])
                    if isinstance(value, dict) and set(value) == {"enc"}:
                        json.loads(cipher.decrypt(value["enc"].encode()))
                        decrypted += 1
            for table, count in manifest["counts"].items():
                if not re.fullmatch(r"[a-z_]+", table) or db.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0] != count:
                    raise BackupError("restored_row_count")
        receipt = {"run_id": manifest["run_id"], "sha256": sha256(artifact), "verified_at": datetime.now(UTC).isoformat(),
                   "checks": {"authenticated": True, "sqlite_integrity": True, "file_checksums": True,
                              "decrypted_column_samples": decrypted, "counts": manifest["counts"]}}
        assert cipher is not None
        token = cipher.encrypt(json.dumps(receipt).encode()).decode()
        (extracted / ".restore-receipt").write_text(token)
        os.chmod(extracted / ".restore-receipt", 0o600)
        (extracted / ".restore-quarantine").write_text("Review the current deletion registry and release checklist before production use.\n")
        extracted.replace(target)
        return receipt


def record_restore_verification(sessions, receipt_path: Path, keys: str) -> dict:
    cipher = data_cipher(keys)
    if cipher is None:
        raise BackupError("backup_key_required")
    receipt = json.loads(cipher.decrypt(receipt_path.read_bytes()))
    with sessions.begin() as db:
        run = db.get(BackupRun, receipt["run_id"])
        if run is None or run.state != "completed" or run.sha256 != receipt["sha256"]:
            raise BackupError("restore_receipt_mismatch")
        run.restored_at = datetime.fromisoformat(receipt["verified_at"])
        run.checks = {**run.checks, "restore": receipt["checks"], "verification": "storage_restored_and_verified"}
    return {"verified": True, "run_id": receipt["run_id"]}


def main(control_settings: Callable[[Any], Any] | None = None) -> int:
    """The backup command; Control's runs through rcm.control.backups, which passes its settings resolver."""
    from rcm.config import get_settings
    from rcm.db.session import create_schema, make_engine, make_session_factory, schema_profile
    from rcm.services.s3_storage import configure

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("create")
    restore = commands.add_parser("restore")
    restore.add_argument("artifact", type=Path)
    restore.add_argument("target", type=Path)
    verify = commands.add_parser("record-verification")
    verify.add_argument("receipt", type=Path)
    args = parser.parse_args()
    settings = get_settings()
    if settings.product_profile == "control":
        if control_settings is None:
            parser.exit(2, "Control's backups run as python -m rcm.control.backups\n")
        settings = control_settings(settings)
    try:
        if args.command == "restore":
            result = restore_backup(args.artifact, args.target, secret_value(settings.data_key))
        else:
            engine = make_engine(secret_value(settings.database_url))
            create_schema(engine, scope="control" if settings.product_profile == "control" else "product",
                      profile=schema_profile(settings))
            sessions = make_session_factory(engine)
            result = (create_backup(settings, sessions, configure(settings)) if args.command == "create" else
                      record_restore_verification(sessions, args.receipt, secret_value(settings.data_key)))
        print(json.dumps(result, default=str))
        return 0
    except Exception as exc:
        print(json.dumps({"state": "failed", "error_code": type(exc).__name__}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
