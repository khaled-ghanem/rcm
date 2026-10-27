"""each branch's own data (docs/admin.md, phase 3): the branch a file of requests or a claim was uploaded for

Revision ID: 0022
Revises: 0021

Idempotent: on a fresh database 0001 already builds the current metadata (these columns included).
"""

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"

COLUMNS = (("batches", "site_id"), ("claims", "site_id"))


def upgrade() -> None:
    bind = op.get_bind()
    for table, column in COLUMNS:
        if column not in {c["name"] for c in sa.inspect(bind).get_columns(table)}:
            op.add_column(table, sa.Column(column, sa.Integer(), nullable=True))
            op.create_index(f"ix_{table}_{column}", table, [column])


def downgrade() -> None:
    for table, column in COLUMNS:
        op.drop_index(f"ix_{table}_{column}", table_name=table)
        op.drop_column(table, column)
