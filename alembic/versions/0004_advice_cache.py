"""advice_cache table

Revision ID: 0004
Revises: 0003

Idempotent: on a fresh database 0001 already creates it (it builds the current metadata).
"""
import sqlalchemy as sa
from alembic import op

from rcm.db.models import AdviceCache

revision = "0004"
down_revision = "0003"


def upgrade() -> None:
    bind = op.get_bind()
    if "advice_cache" not in sa.inspect(bind).get_table_names():
        AdviceCache.__table__.create(bind)


def downgrade() -> None:
    op.drop_table("advice_cache")
