"""name_translations table

Revision ID: 0005
Revises: 0004

Idempotent: on a fresh database 0001 already creates it (it builds the current metadata).
"""
import sqlalchemy as sa
from alembic import op

from rcm.db.models import NameTranslation

revision = "0005"
down_revision = "0004"


def upgrade() -> None:
    bind = op.get_bind()
    if "name_translations" not in sa.inspect(bind).get_table_names():
        NameTranslation.__table__.create(bind)


def downgrade() -> None:
    op.drop_table("name_translations")
