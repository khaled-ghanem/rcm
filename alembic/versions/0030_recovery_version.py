"""Prevent stale reply reviews and encryption rewrites from overwriting changes."""

import sqlalchemy as sa
from alembic import op

revision = "0030"
down_revision = "0029"


def upgrade() -> None:
    if "version" not in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("recovery_packages")}:
        op.add_column("recovery_packages", sa.Column("version", sa.Integer(), nullable=False, server_default="1"))


def downgrade() -> None:
    with op.batch_alter_table("recovery_packages") as batch:
        batch.drop_column("version")
