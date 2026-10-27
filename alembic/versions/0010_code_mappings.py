"""code_mappings (internal service code -> SBS) and claim_items.sbs_code

Revision ID: 0010
Revises: 0009

Idempotent: on a fresh database 0001 already builds the current metadata (this table and column included).
"""

import sqlalchemy as sa
from alembic import op

from rcm.db.world_models import CodeMapping

revision = "0010"
down_revision = "0009"


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if CodeMapping.__tablename__ not in set(inspector.get_table_names()):
        CodeMapping.__table__.create(op.get_bind())
    if "sbs_code" not in {c["name"] for c in inspector.get_columns("claim_items")}:
        op.add_column("claim_items", sa.Column("sbs_code", sa.String(16), nullable=True))


def downgrade() -> None:
    op.drop_column("claim_items", "sbs_code")
    op.drop_table(CodeMapping.__tablename__)
