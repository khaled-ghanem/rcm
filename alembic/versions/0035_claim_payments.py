"""Payments read from NPHIES PaymentReconciliation messages (2026-11-19).

What a payer actually transferred for a claim, one row per line of the reconciliation. Cash is kept apart from the
adjudication (`claim_decisions`): an accepted amount is not money received. Rows are keyed by the claim's reference
and hold no patient data.
"""

import sqlalchemy as sa
from alembic import op

revision = "0035"
down_revision = "0034"


def upgrade() -> None:
    if "claim_payments" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "claim_payments",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(64), nullable=False, index=True),
        sa.Column("claim_ref", sa.String(64), nullable=False, index=True),
        sa.Column("reconciliation_ref", sa.String(64), nullable=False),
        sa.Column("line", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("components", sa.JSON(), nullable=True),
        sa.Column("paid_on", sa.Date(), nullable=False),
        sa.Column("response_ref", sa.String(64), nullable=True),
        sa.Column("payment_ref", sa.String(100), nullable=True),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("tenant_id", "reconciliation_ref", "line", name="uq_claim_payment"),
    )


def downgrade() -> None:
    op.drop_table("claim_payments")
