"""Batch files at rest: an upload and its result workbook hold whatever the hospital put in the file.

With S3 configured (`rcm.services.s3_storage`) every batch file is written here and copied to the bucket under the same
path relative to data_dir (`batches/...`), and a file missing here is fetched from the bucket first, so the API and the
worker can run on different EC2 machines. Encrypted files stay encrypted in the bucket.

A batch file can carry patient ids, diagnoses and complaints (the result workbook repeats the original columns). With
`RCM_DATA_KEY` set both are written encrypted with the same Fernet keys as the claims tables and decrypted in memory
only; the upload is deleted once its batch has finished (`run_batch`), so only the result stays. Files written before a
key was set are still read. The summary, lines and outcomes files carry no patient fields and stay plain.
"""

from __future__ import annotations

from pathlib import Path

from rcm.db.crypto import MissingKey, cipher
from rcm.logging import get_logger
from rcm.services.s3_storage import StoreError, mirror, mirror_key

log = get_logger(__name__)

MAGIC = b"TQENC1\n"  # an encrypted file starts with this; xlsx starts with "PK" and a CSV with its header


def seal(content: bytes) -> bytes:
    """`content` encrypted with RCM_DATA_KEY behind MAGIC, or as it is without a key (also for objects put in S3)."""
    c = cipher()
    return MAGIC + c.encrypt(content) if c is not None else content


def unseal(data: bytes) -> bytes:
    if not data.startswith(MAGIC):
        return data
    c = cipher()
    if c is None:
        raise MissingKey("the file is encrypted: set RCM_DATA_KEY to read it")
    from cryptography.fernet import InvalidToken

    try:
        return c.decrypt(data[len(MAGIC):])
    except InvalidToken as exc:
        raise MissingKey("RCM_DATA_KEY does not open the file") from exc


def write_file(path: str | Path, content: bytes) -> None:
    Path(path).write_bytes(seal(content))
    mirror_file(path)


def mirror_file(path: str | Path) -> None:
    """Copy a local batch file to S3 (when S3 is configured). A failure is raised: a file only here is a lost file."""
    store, key = mirror(), mirror_key(path)
    if store is not None and key is not None and Path(path).is_file():
        store.upload_file(key, Path(path))


def fetch_file(path: str | Path) -> bool:
    """True when the file is here, fetched from S3 if needed (another machine wrote it)."""
    if Path(path).is_file():
        return True
    store, key = mirror(), mirror_key(path)
    if store is None or key is None or not store.exists(key):
        return False
    store.download_file(key, Path(path))
    return True


def remove_file(path: str | Path) -> None:
    Path(path).unlink(missing_ok=True)
    store, key = mirror(), mirror_key(path)
    if store is not None and key is not None:
        try:
            store.delete(key)
        except StoreError as exc:
            log.error("could not delete the copy in S3: %s", type(exc).__name__)


def read_file(path: str | Path) -> bytes:
    fetch_file(path)
    return unseal(Path(path).read_bytes())


def is_encrypted(path: str | Path) -> bool:
    with Path(path).open("rb") as f:
        return f.read(len(MAGIC)) == MAGIC
