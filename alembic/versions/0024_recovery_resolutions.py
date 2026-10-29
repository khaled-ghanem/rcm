"""recovery_resolutions: what the agent made of the paper uploaded for a denied item (the two-stage intake)

Revision ID: 0024
Revises: 0023

Idempotent: on a fresh database 0001 already builds the current metadata (this table included).
"""

import sqlalchemy as sa
from alembic import op

from rcm.db.world_models import RecoveryResolution

revision = "0024"
down_revision = "0023"


def upgrade() -> None:
    bind = op.get_bind()
    if RecoveryResolution.__tablename__ not in set(sa.inspect(bind).get_table_names()):
        RecoveryResolution.__table__.create(bind)


def downgrade() -> None:
    op.drop_table(RecoveryResolution.__tablename__)
