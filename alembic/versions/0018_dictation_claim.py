"""clinical_dictation_encounters.claim_ref: the claim an approved dictation's note joined

Revision ID: 0018
Revises: 0017

Idempotent: on a fresh database 0001 already builds the current metadata (this column included).
"""

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"


def upgrade() -> None:
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("clinical_dictation_encounters")}
    if "claim_ref" not in columns:
        op.add_column("clinical_dictation_encounters", sa.Column("claim_ref", sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column("clinical_dictation_encounters", "claim_ref")
