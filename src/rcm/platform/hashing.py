"""Keyed hashing of identifiers (patients, members, keys, links), in the kernel so every layer hashes the same way."""

from __future__ import annotations

import hashlib
import hmac


def hash_identifier(value: str, secret: str) -> str:
    """HMAC-SHA256 of an identifier. The same value and secret always give the same digest."""
    return hmac.new(secret.encode("utf-8"), value.encode("utf-8"), hashlib.sha256).hexdigest()
