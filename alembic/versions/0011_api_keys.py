"""api_keys: keys hospital systems use to call the machine endpoints (only HMACs are stored)

Revision ID: 0011
Revises: 0010

Idempotent: on a fresh database 0001 already builds the current metadata (this table included).
"""

import sqlalchemy as sa
from alembic import op

from rcm.db.models import ApiKey

revision = "0011"
down_revision = "0010"


def upgrade() -> None:
    if ApiKey.__tablename__ not in set(sa.inspect(op.get_bind()).get_table_names()):
        ApiKey.__table__.create(op.get_bind())


def downgrade() -> None:
    op.drop_table(ApiKey.__tablename__)
