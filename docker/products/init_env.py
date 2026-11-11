"""Create fresh product secrets outside the repository, without printing their values.

Run separately for each product and staging environment. The owner uses the private file to retrieve the initial
password, enrolls MFA, and creates licensed organizations through the owner console. Existing files are never replaced.
scripts/server/teriaq-action runs it on the server when Control provisions a service, with the host's own Python:
it needs nothing outside the standard library (the data key is a Fernet key made from 32 random bytes).
"""

from __future__ import annotations

import argparse
import base64
import os
import secrets
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="Absolute destination outside the repository")
    parser.add_argument("--control", action="store_true", help="Create independent operator credentials")
    args = parser.parse_args()
    path = args.path.expanduser().resolve()
    if path.is_relative_to(Path(__file__).resolve().parents[2]):
        parser.error("Keep the private environment file outside the repository")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    values = {
        "RCM_JWT_SECRET": secrets.token_urlsafe(48),
        "RCM_HASH_SECRET": secrets.token_urlsafe(48),
        "RCM_DATA_KEY": base64.urlsafe_b64encode(os.urandom(32)).decode("ascii"),  # what Fernet.generate_key makes
        "RCM_BOOTSTRAP_ADMIN_USERNAME": "owner",
        "RCM_BOOTSTRAP_ADMIN_PASSWORD": secrets.token_urlsafe(32),
        "RCM_BOOTSTRAP_ADMIN_TENANT": "teriaq-control" if args.control else "teriaq",
        "RCM_PLATFORM_TENANT": "teriaq-control" if args.control else "teriaq",
        "RCM_S3_BUCKET": "",
        "RCM_CONTACT_EMAIL": "",
        "RCM_SUPPORT_EMAIL": "",
    }
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        parser.error("The destination already exists; it has not been changed")
    with os.fdopen(fd, "w") as handle:
        handle.write("# Private deployment secrets. Keep an independently protected recovery copy.\n")
        handle.writelines(f"{key}={value}\n" for key, value in values.items())
    print(f"Private environment created at {path}. Values were not printed.")


if __name__ == "__main__":
    main()
