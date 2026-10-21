"""batch.lang column and unseen_names table

Revision ID: 0002
Revises: 0001

Idempotent: on a fresh database 0001 already creates both (it builds the current metadata).
"""
import sqlalchemy as sa
from alembic import op

from rcm.db.models import UnseenName

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "lang" not in {c["name"] for c in inspector.get_columns("batches")}:
        op.add_column("batches", sa.Column("lang", sa.String(2), nullable=False, server_default="en"))
    if "unseen_names" not in inspector.get_table_names():
        UnseenName.__table__.create(bind)


def downgrade() -> None:
    op.drop_table("unseen_names")
    op.drop_column("batches", "lang")
