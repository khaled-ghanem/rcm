"""Register an initial deployment with an audited filesystem-operator identity, without bypassing human MFA.

Run inside the independent Control deployment. The destination is a private file, never stdout. Normal ongoing
administration uses the authenticated Control UI/API. This command cannot rotate keys or overwrite files.
"""

from __future__ import annotations

import argparse
import os
import secrets
from pathlib import Path
from typing import get_args

from sqlalchemy import select

from rcm.config import get_settings
from rcm.config.settings import ProductProfile, secret_value
from rcm.control.config import control_settings
from rcm.control.models import Deployment
from rcm.control.schemas import DeploymentIn, ReasonIn
from rcm.control.service import register_deployment
from rcm.db.session import make_engine, make_session_factory
from rcm.platform.operations.agent import safe_endpoint


def provision(settings, body: DeploymentIn, destination: Path, endpoint: str, reason: str) -> str:
    settings = control_settings(settings)
    reason = ReasonIn(reason=reason).reason
    endpoint = safe_endpoint(endpoint)
    destination = destination.expanduser().resolve()
    if destination.is_relative_to(Path(__file__).resolve().parents[3]):
        raise ValueError("Keep agent credentials outside the source repository")
    if destination.exists():
        raise FileExistsError("The private agent file already exists; it has not been changed")
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    engine = make_engine(secret_value(settings.database_url))
    sessions = make_session_factory(engine)
    created = False
    try:
        with sessions.begin() as db:
            if db.scalar(select(Deployment.id).where(Deployment.name == body.name, Deployment.enabled.is_(True))):
                raise ValueError("An active deployment with this name already exists; use Control for key rotation")
            row, key = register_deployment(db, body, secret_value(settings.hash_secret), "bootstrap:deployment-registration", reason=reason)
            identifier = row.id
            values = {"RCM_CONTROL_AGENT_URL": endpoint, "RCM_CONTROL_AGENT_KEY": key}
            if body.product != "control":
                # A reporter does not inherit product or Control authentication/encryption secrets.
                # The Control maintenance process instead retains its own deployment's identity and backup keys.
                values.update(RCM_JWT_SECRET=secrets.token_urlsafe(48), RCM_HASH_SECRET=secrets.token_urlsafe(48),
                              RCM_S3_BUCKET="", RCM_PULL_MODELS_ON_START="0")
            fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            created = True
            with os.fdopen(fd, "w") as handle:
                handle.write("# Private read-only reporter identity. Never publish this file.\n")
                handle.writelines(f"{name}={value}\n" for name, value in values.items())
                handle.flush()
                os.fsync(handle.fileno())
        return identifier
    except BaseException:
        if created:
            destination.unlink(missing_ok=True)
        raise
    finally:
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True)
    parser.add_argument("--environment", choices=["production", "staging", "demo"], required=True)
    parser.add_argument("--product", choices=list(get_args(ProductProfile)), required=True)
    parser.add_argument("--region", default="unverified")
    parser.add_argument("--console-url")
    parser.add_argument("--agent-env", type=Path, required=True)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--reason", required=True)
    args = parser.parse_args()
    try:
        body = DeploymentIn(name=args.name, environment=args.environment, product=args.product, region=args.region,
                            console_url=args.console_url)
        identifier = provision(get_settings(), body, args.agent_env, args.endpoint, args.reason)
    except (ValueError, OSError) as exc:
        # Do not print exception inputs: configuration validation can contain private values.
        parser.exit(1, f"Provisioning failed ({type(exc).__name__}); no credentials were printed.\n")
    print(f"Deployment {identifier} registered with an audit record. Private agent file created.")


if __name__ == "__main__":
    main()
