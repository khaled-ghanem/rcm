"""Two-step sign-in with an authenticator app (docs/SECURITY.md, "Two-step sign-in").

A time-based one-time password (TOTP, RFC 6238: HMAC-SHA1, 6 digits, 30-second steps) from an app such as Microsoft or
Google Authenticator, on top of the password. The choices follow NIST SP 800-63B and common practice:

- the secret is 160 random bits (RFC 4226's recommendation), shown once as a QR code and as text, and kept sealed
  (Fernet) with a key derived from the server's hash secret, so a copy of the database alone does not give it away;
- a code is accepted one step either side of now (clock drift) and only once: the step it matched is stored and no
  code of that step or an earlier one is accepted again (replay);
- wrong codes are throttled per account by the sign-in routes (five in five minutes);
- ten single-use recovery codes are made at enrolment and stored only as HMACs; making new ones voids the old;
- administrators must use it (Teriaq's owner included), and a hospital may require it of everyone (`policy` "all");
  the server switch `mfa_required` (REQUIRE_MFA) is on by default in prod only, and Teriaq's owner may make it
  `optional` for one organization (a development or demonstration one): nobody there is made to set it up;
- a browser where the code was entered may be trusted for a while (rcm.api.grants), so the code is not asked there
  at every sign-in;
- an administrator who lost the phone and the codes is reset by another administrator of the hospital (or by
  Teriaq's owner for a hospital's last admin; the owner's own account from the command line), always audited.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import struct
from datetime import UTC, datetime
from functools import lru_cache

from rcm.db.models import UserAccount
from rcm.platform.hashing import hash_identifier

STEP = 30
DIGITS = 6
DRIFT = 1  # steps accepted either side of now
RECOVERY_COUNT = 10
RECOVERY_ALPHABET = "23456789abcdefghjkmnpqrstuvwxyz"  # no 0/o, 1/l/i: read off a sheet of paper without doubt
POLICIES = ("admins", "all", "optional")
_CODE = re.compile(r"^\d{6}$")


class MfaError(ValueError):
    """The code or the state does not allow this step (the message says why)."""


# ---- the one-time codes -------------------------------------------------------------------------------------------

def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def code_at(secret: str, step: int, digits: int = DIGITS, digest=hashlib.sha1) -> str:
    """The code of one time step (RFC 4226 dynamic truncation over the step counter)."""
    key = base64.b32decode(secret.upper() + "=" * (-len(secret) % 8))
    mac = hmac.new(key, struct.pack(">Q", step), digest).digest()
    offset = mac[-1] & 0x0F
    value = (struct.unpack(">I", mac[offset:offset + 4])[0] & 0x7FFFFFFF) % 10 ** digits
    return f"{value:0{digits}d}"


def matching_step(secret: str, code: str, now: float, last_step: int | None) -> int | None:
    """The step the code belongs to (now, one before or one after), or None; never a step already used."""
    code = re.sub(r"[\s-]", "", code or "")
    if not _CODE.match(code):
        return None
    current = int(now // STEP)
    for step in range(current - DRIFT, current + DRIFT + 1):
        if (last_step is None or step > last_step) and hmac.compare_digest(code_at(secret, step), code):
            return step
    return None


def otpauth_uri(secret: str, account: str, issuer: str) -> str:
    from urllib.parse import quote

    label = quote(f"{issuer}:{account}", safe="@:")
    return (f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}"
            f"&algorithm=SHA1&digits={DIGITS}&period={STEP}")


def qr_image(uri: str) -> str:
    """The QR code as an SVG data address for an <img> (dark modules on a light square, so it scans in the dark theme
    too; a data address, so the page never inserts markup)."""
    import segno

    return segno.make(uri, error="m").svg_data_uri(scale=5, border=3, dark="#0a1c24", light="#ffffff")


# ---- the secret at rest -------------------------------------------------------------------------------------------

@lru_cache(maxsize=4)
def _fernet(hash_secret: str):
    from cryptography.fernet import Fernet

    key = hashlib.sha256(f"{hash_secret}:mfa-secret".encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def seal(secret: str, hash_secret: str) -> str:
    return _fernet(hash_secret).encrypt(secret.encode("ascii")).decode("ascii")


def unseal(sealed: str, hash_secret: str) -> str:
    from cryptography.fernet import InvalidToken

    try:
        return _fernet(hash_secret).decrypt(sealed.encode("ascii")).decode("ascii")
    except InvalidToken as exc:
        raise MfaError("the stored two-step secret cannot be read (the server's hash secret changed)") from exc


# ---- recovery codes -----------------------------------------------------------------------------------------------

def _clean_recovery(code: str) -> str:
    return re.sub(r"[\s-]", "", (code or "").lower())


def _recovery_hash(code: str, account_id: int, hash_secret: str) -> str:
    return hash_identifier(_clean_recovery(code), f"{hash_secret}:mfa-recovery:{account_id}")


def new_recovery_codes(row: UserAccount, hash_secret: str) -> list[str]:
    """Ten fresh codes (shown once); the account keeps only their HMACs, and any older codes stop working."""
    codes = []
    for _ in range(RECOVERY_COUNT):
        raw = "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(10))
        codes.append(f"{raw[:5]}-{raw[5:]}")
    row.mfa_recovery = [_recovery_hash(c, row.id, hash_secret) for c in codes]
    return codes


def use_recovery_code(row: UserAccount, code: str, hash_secret: str) -> bool:
    if len(_clean_recovery(code)) != 10:
        return False
    digest = _recovery_hash(code, row.id, hash_secret)
    left = list(row.mfa_recovery or [])
    for i, kept in enumerate(left):
        if hmac.compare_digest(kept, digest):
            row.mfa_recovery = left[:i] + left[i + 1:]  # a new list: SQLAlchemy sees the change
            return True
    return False


def recovery_left(row: UserAccount) -> int:
    return len(row.mfa_recovery or [])


# ---- the account's state ------------------------------------------------------------------------------------------

def enabled(row: UserAccount) -> bool:
    return bool(row.mfa_secret)


def policy_of(config: dict | None) -> str:
    value = ((config or {}).get("security") or {}).get("mfa")
    return value if value in POLICIES else "admins"


def required(row: UserAccount, config: dict | None, switched_on: bool) -> bool:
    """Whether this person must use two-step sign-in: every administrator, or everyone when the hospital says so."""
    policy = policy_of(config)
    if not switched_on or policy == "optional":
        return False
    return row.role == "admin" or policy == "all"


def begin_enrolment(row: UserAccount, hash_secret: str) -> str:
    """A new secret waiting for its first code (a second call replaces it; the enabled one, if any, is untouched)."""
    secret = new_secret()
    row.mfa_pending = seal(secret, hash_secret)
    return secret


def finish_enrolment(row: UserAccount, code: str, hash_secret: str, now: float) -> list[str]:
    """The first code proves the app holds the secret: two-step sign-in is on, and the recovery codes are made."""
    if not row.mfa_pending:
        raise MfaError("start the set-up first")
    secret = unseal(row.mfa_pending, hash_secret)
    step = matching_step(secret, code, now, None)
    if step is None:
        raise MfaError("that code is not the one the app shows now")
    row.mfa_secret, row.mfa_pending = row.mfa_pending, None
    row.mfa_last_step, row.mfa_enabled_at = step, datetime.now(UTC)
    return new_recovery_codes(row, hash_secret)


def verify(row: UserAccount, code: str, hash_secret: str, now: float) -> str | None:
    """"otp" or "recovery" when the code opens the account (and is used up), else None."""
    if not enabled(row):
        return None
    try:
        step = matching_step(unseal(row.mfa_secret or "", hash_secret), code, now, row.mfa_last_step)
    except MfaError:  # an unreadable secret still lets a recovery code in
        step = None
    if step is not None:
        row.mfa_last_step = step
        return "otp"
    if use_recovery_code(row, code, hash_secret):
        return "recovery"
    return None


def reset(row: UserAccount) -> None:
    """Off: the person sets it up again at the next sign-in (when it is required of them)."""
    row.mfa_secret = row.mfa_pending = None
    row.mfa_last_step = row.mfa_enabled_at = None
    row.mfa_recovery = None


def state(row: UserAccount, config: dict | None, switched_on: bool) -> dict:
    return {"enabled": enabled(row), "required": required(row, config, switched_on),
            "enabled_at": row.mfa_enabled_at, "recovery_left": recovery_left(row)}
