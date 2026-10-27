"""batches.kind and recovery_cases

Revision ID: 0006
Revises: 0005

Idempotent: on a fresh database 0001 already builds the current metadata (kind column and recovery_cases included).
"""
import sqlalchemy as sa
from alembic import op

from rcm.db.models import RecoveryCase

revision = "0006"
down_revision = "0005"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "kind" not in {c["name"] for c in inspector.get_columns("batches")}:
        op.add_column("batches", sa.Column("kind", sa.String(16), nullable=False, server_default="audit"))
    if "recovery_cases" not in inspector.get_table_names():
        RecoveryCase.__table__.create(bind)


def downgrade() -> None:
    op.drop_table("recovery_cases")
    op.drop_column("batches", "kind")
