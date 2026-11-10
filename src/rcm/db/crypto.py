"""Encryption at rest for the clinical text of the claims tables (a claim's diagnoses, a document's sections).

A real hospital's claims carry diagnoses and clinical notes. With `RCM_DATA_KEY` set (a Fernet key, or several separated
by commas: the first encrypts and all decrypt, so a key can be rotated) these columns are stored as {"enc": token};
reads decrypt transparently, so the tools and the agent never see the difference. Without a key the columns hold plain
JSON, which is acceptable for synthetic worlds only: loading a real tenant's claims in prod requires the key
(`rcm.claims.ingest`). Make a key with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from sqlalchemy.types import JSON, TypeDecorator

from rcm.config import get_settings
from rcm.config.settings import secret_value


class MissingKey(RuntimeError):
    """Encrypted rows exist but no key is configured (or the key does not open them)."""


@lru_cache(maxsize=4)
def _cipher(keys: str):
    parts = [k.strip() for k in keys.split(",") if k.strip()]
    if not parts:
        return None
    from cryptography.fernet import Fernet, MultiFernet  # only needed when a key is set

    return MultiFernet([Fernet(k.encode("ascii")) for k in parts])


def cipher():
    return _cipher(secret_value(get_settings().data_key))


def encrypting() -> bool:
    return cipher() is not None


class EncryptedJSON(TypeDecorator):
    """A JSON column whose value is encrypted when a data key is configured. The column type stays JSON, so existing
    databases need no migration and plain rows written before a key was set are still read."""

    impl = JSON
    cache_ok = True

    def process_bind_param(self, value: Any, dialect) -> Any:
        c = cipher()
        if value is None or c is None:
            return value
        return {"enc": c.encrypt(json.dumps(value, ensure_ascii=False).encode("utf-8")).decode("ascii")}

    def process_result_value(self, value: Any, dialect) -> Any:
        if not (isinstance(value, dict) and set(value) == {"enc"}):
            return value
        c = cipher()
        if c is None:
            raise MissingKey("claims data is encrypted: set RCM_DATA_KEY to read it")
        from cryptography.fernet import InvalidToken

        try:
            return json.loads(c.decrypt(value["enc"].encode("ascii")))
        except InvalidToken as exc:
            raise MissingKey("RCM_DATA_KEY does not open the stored claims data") from exc
