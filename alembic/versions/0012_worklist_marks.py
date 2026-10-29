"""worklist_marks: done / not a problem per issue of the correction worklist

Revision ID: 0012
Revises: 0011

Idempotent: on a fresh database 0001 already builds the current metadata (this table included).
"""

import sqlalchemy as sa
from alembic import op

from rcm.db.models import WorklistMark

revision = "0012"
down_revision = "0011"


def upgrade() -> None:
    if WorklistMark.__tablename__ not in set(sa.inspect(op.get_bind()).get_table_names()):
        WorklistMark.__table__.create(op.get_bind())


def downgrade() -> None:
    op.drop_table(WorklistMark.__tablename__)
