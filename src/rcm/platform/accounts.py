"""People's accounts: password hashing, the first admin, and a command line to make accounts.

Passwords are hashed with scrypt (the standard library, no extra package): a random 16-byte salt and the cost in the
stored string, so the cost can rise later without breaking old hashes. Verification is constant-time, and an unknown
name still costs one hash so the answer time does not tell which names exist.

    python -m rcm.platform.accounts create --username khaled --role admin --tenant demo   # asks for the password
    python -m rcm.platform.accounts password --username khaled                            # sets a new one
    python -m rcm.platform.accounts mfa-reset --username khaled    # two-step sign-in off (a lost phone); set up again next time
"""

from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import hmac
import os
import re
import sys
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from rcm.config.settings import secret_value
from rcm.db.models import AuditLog, Tenant, UserAccount
from rcm.logging import get_logger

log = get_logger(__name__)
N, R, P = 2**14, 8, 1  # scrypt cost: about 16 MB and a few tens of milliseconds per hash
MIN_PASSWORD = 10
USERNAME = re.compile(r"^[a-z0-9][a-z0-9._-]{2,63}$")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_DUMMY = None  # a real hash, verified against when a name is unknown (same time either way)


class AccountError(ValueError):
    """An account cannot be made or changed as asked (the message says why)."""


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=N, r=R, p=P, dklen=32)
    return f"scrypt${N}${R}${P}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        kind, n, r, p, salt, digest = stored.split("$")
        if kind != "scrypt":
            return False
        want = base64.b64decode(digest)
        got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                             dklen=len(want))
        return hmac.compare_digest(got, want)
    except (ValueError, TypeError):
        return False


def normalize_username(name: str) -> str:
    return str(name or "").strip().lower()


def check_password(password: str) -> None:
    if len(password or "") < MIN_PASSWORD:
        raise AccountError(f"the password needs at least {MIN_PASSWORD} characters")
    if password.strip() != password:
        raise AccountError("the password cannot start or end with a space")


def find_and_verify(db: Session, username: str, password: str) -> UserAccount | None:
    """The active account with this name and password, else None (one hash is computed either way)."""
    global _DUMMY
    row = db.scalar(select(UserAccount).where(UserAccount.username == normalize_username(username)))
    if row is None or not row.active:
        if _DUMMY is None:
            _DUMMY = hash_password(os.urandom(12).hex())
        verify_password(password, _DUMMY)
        return None
    return row if verify_password(password, row.password_hash) else None


def create_account(db: Session, *, tenant_id: str, username: str, password: str, role: str, created_by: str,
                   display_name: str | None = None, email: str | None = None,
                   services: list[str] | None = None) -> UserAccount:
    name = normalize_username(username)
    if not USERNAME.match(name):
        raise AccountError("the user name takes 3-64 letters, digits, dots, dashes or underscores")
    if role not in ("viewer", "operator", "branch_admin", "admin"):
        raise AccountError(f"unknown role {role!r}")
    check_password(password)
    if db.scalar(select(UserAccount.id).where(UserAccount.username == name)) is not None:
        raise AccountError(f"the user name {name} is taken")
    if db.get(Tenant, tenant_id) is None:
        db.add(Tenant(id=tenant_id, name=tenant_id))
    row = UserAccount(tenant_id=tenant_id, username=name, display_name=(display_name or name).strip()[:100] or name,
                      role=role, password_hash=hash_password(password), created_by=created_by,
                      password_changed_at=datetime.now(UTC), email=check_email(email), services=services)
    db.add(row)
    db.flush()
    db.add(AuditLog(tenant_id=tenant_id, user_id=created_by, action="account_created", object_type="account",
                    object_id=str(row.id)))
    return row


def active_admins(db: Session, tenant_id: str) -> int:
    return db.scalar(select(func.count()).select_from(UserAccount).where(
        UserAccount.tenant_id == tenant_id, UserAccount.role == "admin", UserAccount.active.is_(True))) or 0


def bootstrap_admin(sessions: sessionmaker[Session], username: str, password: str, tenant_id: str) -> bool:
    """Make the first admin from the environment when no account has that name yet; True when one was made."""
    if not username or not password:
        return False
    with sessions() as db:
        if db.scalar(select(UserAccount.id).where(UserAccount.username == normalize_username(username))) is not None:
            return False
        try:
            create_account(db, tenant_id=tenant_id, username=username, password=password, role="admin",
                           created_by="bootstrap", display_name=username)
        except AccountError as exc:
            log.error("bootstrap admin not made: %s", exc)
            return False
        db.commit()
    log.info("bootstrap admin account made for tenant %s", tenant_id)
    return True


def check_email(email: str | None) -> str | None:
    """An address for reminders, or None; refuses what is plainly not one."""
    email = (email or "").strip()
    if not email:
        return None
    if not EMAIL.match(email):
        raise AccountError("the e-mail address does not look right")
    return email[:200]


def account_payload(row: UserAccount) -> dict:
    return {"id": row.id, "username": row.username, "display_name": row.display_name, "role": row.role,
            "active": row.active, "created_by": row.created_by, "created_at": row.created_at,
            "last_login_at": row.last_login_at, "email": row.email, "services": row.services, "sites": row.sites,
            "mfa": bool(row.mfa_secret), "service_roles": row.service_roles}


def main(argv: list[str] | None = None) -> int:
    from rcm.config import get_settings
    from rcm.db.session import create_schema, make_engine, make_session_factory, schema_profile

    ap = argparse.ArgumentParser(description="Make or change a web sign-in account")
    sub = ap.add_subparsers(dest="command", required=True)
    make = sub.add_parser("create")
    make.add_argument("--username", required=True)
    make.add_argument("--role", default="operator", choices=("viewer", "operator", "admin"))
    make.add_argument("--tenant", default="demo")
    make.add_argument("--name", default=None, help="the name shown in the app")
    change = sub.add_parser("password")
    change.add_argument("--username", required=True)
    lost = sub.add_parser("mfa-reset", help="turn two-step sign-in off for someone who lost their phone and codes "
                                            "(Teriaq's owner: the only way back in; check who asks first)")
    lost.add_argument("--username", required=True)
    args = ap.parse_args(argv)
    settings = get_settings()
    engine = make_engine(secret_value(settings.database_url))
    create_schema(engine, profile=schema_profile(settings))
    sessions = make_session_factory(engine)
    if args.command == "mfa-reset":
        from rcm.admin import mfa

        with sessions() as db:
            found = db.scalar(select(UserAccount).where(UserAccount.username == normalize_username(args.username)))
            if found is None:
                print("no account has that user name", file=sys.stderr)
                return 2
            mfa.reset(found)
            db.add(AuditLog(tenant_id=found.tenant_id, user_id="cli", action="mfa_reset", object_type="account",
                            object_id=str(found.id)))
            db.commit()
            print(f"{found.username}: two-step sign-in is off; it is set up again at the next sign-in")
        return 0
    password = getpass.getpass("Password: ")
    if password != getpass.getpass("Again: "):
        print("the two passwords differ", file=sys.stderr)
        return 2
    with sessions() as db:
        try:
            if args.command == "create":
                row = create_account(db, tenant_id=args.tenant, username=args.username, password=password,
                                     role=args.role, created_by="cli", display_name=args.name)
            else:
                check_password(password)
                found = db.scalar(select(UserAccount).where(UserAccount.username == normalize_username(args.username)))
                if found is None:
                    raise AccountError("no account has that user name")
                row = found
                row.password_hash, row.password_changed_at = hash_password(password), datetime.now(UTC)
        except AccountError as exc:
            print(exc, file=sys.stderr)
            return 2
        db.commit()
        print(f"{row.username} ({row.role}, tenant {row.tenant_id}): done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
