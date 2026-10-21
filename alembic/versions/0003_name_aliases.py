"""name_aliases table

Revision ID: 0003
Revises: 0002

Idempotent: on a fresh database 0001 already creates it (it builds the current metadata).
"""
import sqlalchemy as sa
from alembic import op

from rcm.db.models import NameAlias

revision = "0003"
down_revision = "0002"


def upgrade() -> None:
    bind = op.get_bind()
    if "name_aliases" not in sa.inspect(bind).get_table_names():
        NameAlias.__table__.create(bind)


def downgrade() -> None:
    op.drop_table("name_aliases")
