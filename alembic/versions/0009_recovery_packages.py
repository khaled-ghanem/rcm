"""recovery_packages: the agent's packages and their review

Revision ID: 0009
Revises: 0008

Idempotent: on a fresh database 0001 already builds the current metadata (this table included).
"""

import sqlalchemy as sa
from alembic import op

from rcm.db.world_models import RecoveryPackage

revision = "0009"
down_revision = "0008"


def upgrade() -> None:
    if RecoveryPackage.__tablename__ not in set(sa.inspect(op.get_bind()).get_table_names()):
        RecoveryPackage.__table__.create(op.get_bind())


def downgrade() -> None:
    op.drop_table(RecoveryPackage.__tablename__)
