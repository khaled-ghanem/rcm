"""Control's Ed25519 signing key: Control signs each entitlement snapshot and every product deployment verifies it.

`python -m rcm.control.keys --env <path>` writes a new private key into Control's private env file (mode 600) and
prints only the public key, which goes into each product deployment's `RCM_CONTROL_PUBLIC_KEY`. The private key is
never printed or logged, and an env file that already holds one is left unchanged: rotating means writing a new file
and giving every deployment the new public key.
"""

from __future__ import annotations

import argparse
import base64
import os
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

SIGNING_VARIABLE = "RCM_CONTROL_SIGNING_KEY"
PUBLIC_VARIABLE = "RCM_CONTROL_PUBLIC_KEY"


def generate() -> tuple[str, str]:
    """(private, public), each the base64 of the 32 raw bytes."""
    private = Ed25519PrivateKey.generate()
    raw = private.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    public = private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return base64.b64encode(raw).decode(), base64.b64encode(public).decode()


def sign(payload: bytes, private_b64: str) -> str:
    private = Ed25519PrivateKey.from_private_bytes(base64.b64decode(private_b64, validate=True))
    return base64.b64encode(private.sign(payload)).decode()


def public_of(private_b64: str) -> str:
    private = Ed25519PrivateKey.from_private_bytes(base64.b64decode(private_b64, validate=True))
    return base64.b64encode(private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()


def write_env(path: Path) -> str:
    """Add a new private key to the env file (created with mode 600) and return the public key."""
    path = path.expanduser().resolve()
    if path.is_relative_to(Path(__file__).resolve().parents[3]):
        raise ValueError("Keep Control's private env file outside the source repository")
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    if any(line.strip().startswith(SIGNING_VARIABLE + "=") for line in lines):
        raise FileExistsError("This env file already holds a signing key; it has not been changed")
    private, public = generate()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(path.name + ".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    written = False
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.writelines(line + "\n" for line in lines)
            handle.write(f"{SIGNING_VARIABLE}={private}\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
        written = True
    finally:
        if not written:  # a failed write never leaves the private key behind in the temporary file
            temporary.unlink(missing_ok=True)
    return public


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", type=Path, required=True, help="Control's private env file")
    args = parser.parse_args(argv)
    try:
        public = write_env(args.env)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"No key written ({type(exc).__name__}); nothing secret was printed.\n")
    print(f"{PUBLIC_VARIABLE}={public}")


if __name__ == "__main__":
    main()
