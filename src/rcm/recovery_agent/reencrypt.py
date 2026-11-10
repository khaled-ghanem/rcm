"""Re-encrypt legacy reply evidence without printing clinical content.

Run `python -m rcm.recovery_agent.reencrypt --tenant TENANT` to count replies.
Add `--apply` after checking the configured database and retaining a secure backup.
The configured data key is required. Other configured keys remain valid for reads.
"""

from __future__ import annotations

import argparse

from sqlalchemy import func, select
from sqlalchemy.orm import attributes

from rcm.config import get_settings
from rcm.config.settings import secret_value
from rcm.db.crypto import MissingKey, encrypting
from rcm.db.session import make_engine, make_session_factory
from rcm.db.world_models import RecoveryPackage


def rewrite(sessions, tenant: str, apply: bool = False) -> int:
    if not encrypting():
        raise MissingKey("RCM_DATA_KEY is required to re-encrypt replies")
    count = 0
    with sessions() as db:
        if not apply:
            return int(db.scalar(select(func.count(RecoveryPackage.id)).where(
                RecoveryPackage.tenant_id == tenant)) or 0)
        # Lock before reading so a concurrent review cannot be overwritten.
        query = select(RecoveryPackage).where(RecoveryPackage.tenant_id == tenant)
        for row in db.scalars(query.with_for_update().execution_options(yield_per=100)):
            count += 1
            attributes.flag_modified(row, "body")
            if count % 100 == 0:
                db.flush()
        db.commit()
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    engine = make_engine(secret_value(get_settings().database_url))
    try:
        count = rewrite(make_session_factory(engine), args.tenant, args.apply)
        print(f"Replies {'re-encrypted' if args.apply else 'matched (dry run)'}: {count}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
