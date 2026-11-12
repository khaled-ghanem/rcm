"""The files prospects upload in their own demo trial space (owner decision, 2026-11-12).

Each demo key may open a private trial space (tenant `trial-<key id>`); its uploads are kept, encrypted, for the owner
to download after the trial. `trial_files` lists them; the files themselves live in the deployment's file store.
"""

import sqlalchemy as sa
from alembic import op

revision = "0033"
down_revision = "0032"


def upgrade() -> None:
    if "trial_files" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "trial_files",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(64), nullable=False, index=True),
        sa.Column("invite_id", sa.Integer(), nullable=False, index=True),
        sa.Column("service", sa.String(32), nullable=False),
        sa.Column("path", sa.String(300), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("stored_as", sa.String(300), nullable=False),
        sa.Column("created_by", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("trial_files")
