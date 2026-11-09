"""Where files live: Amazon S3 on EC2 (`RCM_S3_BUCKET` / `AWS_S3_BUCKET`), the local `data_dir` on a laptop.

Every file the services write goes through a `FileStore`, named by a key:

* `uploads/doctor_audio/<tenant>/<encounter>.<ext>`: a doctor's recording (dictation);
* `exports/recovery_appeals/<tenant>/<name>`: appeal letters and necessity notes made for a person to send;
* `batches/<file>`: uploaded batch files and their results, mirrored by `rcm.batch.storage` so the API and the worker
  can run on different machines (written locally, copied to S3, fetched back when missing);
* `models/...` and `reference_data/...`: model weights and reference catalogues, moved by `scripts/aws_sync.py`.

Content that can hold patient data is encrypted with `RCM_DATA_KEY` before it leaves the process (`rcm.batch.storage`
MAGIC + Fernet) and S3 encrypts it again at rest (SSE-S3, or SSE-KMS with `RCM_S3_KMS_KEY_ID`). Credentials are never
settings: boto3 takes them from the EC2 instance role, or AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY on a laptop.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Protocol

from rcm.logging import get_logger

log = get_logger(__name__)


class StoreError(RuntimeError):
    """The store could not be reached or refused the request; the message never contains file content."""


def audio_key(tenant_id: str, encounter_id: str, suffix: str) -> str:
    return f"uploads/doctor_audio/{tenant_id}/{encounter_id}{suffix}"


def appeal_key(tenant_id: str, name: str) -> str:
    return f"exports/recovery_appeals/{tenant_id}/{name}"


class FileStore(Protocol):
    kind: str

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str: ...
    def get_bytes(self, key: str) -> bytes: ...
    def exists(self, key: str) -> bool: ...
    def delete(self, key: str) -> None: ...
    def upload_file(self, key: str, path: Path) -> None: ...
    def download_file(self, key: str, path: Path) -> None: ...
    def keys(self, prefix: str) -> list[str]: ...


class LocalStore:
    """Keys are paths under `root` (the laptop and the tests)."""

    kind = "local"

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if self.root.resolve() not in path.parents:
            raise StoreError("key outside the store")
        return path

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return key

    def get_bytes(self, key: str) -> bytes:
        try:
            return self._path(key).read_bytes()
        except FileNotFoundError as exc:
            raise StoreError("not found") from exc

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def upload_file(self, key: str, path: Path) -> None:
        target = self._path(key)
        if target != Path(path).resolve():
            self.put_bytes(key, Path(path).read_bytes())

    def download_file(self, key: str, path: Path) -> None:
        source = self._path(key)
        if source != Path(path).resolve():
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_bytes(self.get_bytes(key))

    def keys(self, prefix: str) -> list[str]:
        base = self._path(prefix) if prefix else self.root
        if not base.exists():
            return []
        files = [base] if base.is_file() else [p for p in base.rglob("*") if p.is_file()]
        return sorted(p.relative_to(self.root).as_posix() for p in files)


class S3Store:
    kind = "s3"

    def __init__(self, bucket: str, prefix: str = "", region: str = "", kms_key_id: str = "", client=None) -> None:
        if not bucket:
            raise ValueError("bucket is required")
        self.bucket, self.prefix = bucket, prefix.strip("/") + "/" if prefix.strip("/") else ""
        self.kms_key_id = kms_key_id
        if client is None:
            import boto3  # optional dependency (pip install '.[aws]')

            client = boto3.client("s3", region_name=region or None)
        self._s3 = client
        from botocore.exceptions import BotoCoreError, ClientError

        self._errors = (BotoCoreError, ClientError)

    def _key(self, key: str) -> str:
        return self.prefix + key.lstrip("/")

    def _encryption(self) -> dict:
        if self.kms_key_id:
            return {"ServerSideEncryption": "aws:kms", "SSEKMSKeyId": self.kms_key_id}
        return {"ServerSideEncryption": "AES256"}

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        try:
            self._s3.put_object(Bucket=self.bucket, Key=self._key(key), Body=data, ContentType=content_type,
                                **self._encryption())
        except self._errors as exc:
            raise StoreError(f"s3 put failed: {type(exc).__name__}") from None
        return key

    def get_bytes(self, key: str) -> bytes:
        try:
            body = self._s3.get_object(Bucket=self.bucket, Key=self._key(key))["Body"]
            try:
                return body.read()
            finally:
                body.close()
        except self._errors as exc:
            raise StoreError(f"s3 get failed: {type(exc).__name__}") from None

    def exists(self, key: str) -> bool:
        try:
            self._s3.head_object(Bucket=self.bucket, Key=self._key(key))
            return True
        except self._errors:
            return False

    def delete(self, key: str) -> None:
        try:
            self._s3.delete_object(Bucket=self.bucket, Key=self._key(key))
        except self._errors as exc:
            raise StoreError(f"s3 delete failed: {type(exc).__name__}") from None

    def upload_file(self, key: str, path: Path) -> None:
        try:
            self._s3.upload_file(str(path), self.bucket, self._key(key), ExtraArgs=self._encryption())
        except self._errors as exc:
            raise StoreError(f"s3 upload failed: {type(exc).__name__}") from None

    def download_file(self, key: str, path: Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        try:
            self._s3.download_file(self.bucket, self._key(key), str(path))
        except self._errors as exc:
            raise StoreError(f"s3 download failed: {type(exc).__name__}") from None

    def keys(self, prefix: str) -> list[str]:
        out = []
        try:
            for page in self._s3.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=self._key(prefix)):
                out += [obj["Key"][len(self.prefix):] for obj in page.get("Contents", [])]
        except self._errors as exc:
            raise StoreError(f"s3 list failed: {type(exc).__name__}") from None
        return sorted(out)


_store: FileStore | None = None
_root: Path | None = None  # the local folder S3 keys mirror (data_dir)
_guard = threading.Lock()


def store_for(settings) -> FileStore:
    if settings.s3_bucket:
        return S3Store(settings.s3_bucket, settings.s3_prefix, settings.aws_region, settings.s3_kms_key_id)
    return LocalStore(settings.data_dir)


def configure(settings) -> FileStore:
    """Set the process's store from the settings (the API and the worker call it at start)."""
    global _store, _root
    with _guard:
        _store, _root = store_for(settings), Path(settings.data_dir)
        log.info("file store: %s", _store.kind)
        return _store


def mirror_key(path: str | Path) -> str | None:
    """The S3 key of a local file under data_dir (None when outside it or nothing is configured)."""
    if _root is None:
        return None
    try:
        return Path(path).resolve().relative_to(_root.resolve()).as_posix()
    except ValueError:
        return None


def mirror() -> FileStore | None:
    """The configured store when it is remote (S3): local files then have a copy there."""
    return _store if _store is not None and _store.kind != "local" else None


def get_store() -> FileStore | None:
    """The configured store; None before `configure` (scripts and tests that never configured one)."""
    return _store


def reset() -> None:
    global _store, _root
    with _guard:
        _store, _root = None, None
