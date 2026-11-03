"""Denial Recovery's queues (docs/recovery_change_plan.md, sprint 1): what people decided about a line (written off,
sent to patient accounts), saved sheet layouts (the column mapper), each person's payers, the hospital's own patient and
visit numbers on a claim (encrypted)

Revision ID: 0026
Revises: 0025

Idempotent: on a fresh database 0001 already builds the current metadata (these tables and columns included).
"""

import sqlalchemy as sa
from alembic import op

from rcm.db.world_models import ApprovalLink, RecoveryLineState, UploadProfile

revision = "0026"
down_revision = "0025"

COLUMNS = (("user_accounts", "payers", sa.JSON()), ("claims", "identifiers", sa.JSON()),
           ("claim_items", "details", sa.JSON()))


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    for model in (RecoveryLineState, UploadProfile, ApprovalLink):
        if model.__tablename__ not in tables:
            model.__table__.create(bind)
    for table, column, kind in COLUMNS:
        if column not in {c["name"] for c in sa.inspect(bind).get_columns(table)}:
            op.add_column(table, sa.Column(column, kind, nullable=True))


def downgrade() -> None:
    for table, column, _ in COLUMNS:
        op.drop_column(table, column)
    op.drop_table(ApprovalLink.__tablename__)
    op.drop_table(UploadProfile.__tablename__)
    op.drop_table(RecoveryLineState.__tablename__)
