"""Keep actual payer response receipt separate from adjudication date.

Revision ID: 0029
Revises: 0028
"""

import sqlalchemy as sa
from alembic import op

revision = "0029"
down_revision = "0028"


def upgrade() -> None:
    if "received_on" not in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("claim_decisions")}:
        op.add_column("claim_decisions", sa.Column("received_on", sa.Date(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("claim_decisions") as batch:
        batch.drop_column("received_on")
