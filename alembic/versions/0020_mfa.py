"""two-step sign-in (docs/SECURITY.md, "Two-step sign-in"): the authenticator secret, set-up, replay guard and recovery codes

Revision ID: 0020
Revises: 0019

Idempotent: on a fresh database 0001 already builds the current metadata (these columns included).
"""

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"

COLUMNS = (("mfa_secret", sa.Text()), ("mfa_pending", sa.Text()), ("mfa_last_step", sa.Integer()),
           ("mfa_enabled_at", sa.DateTime(timezone=True)), ("mfa_recovery", sa.JSON()))


def upgrade() -> None:
    have = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("user_accounts")}
    for column, kind in COLUMNS:
        if column not in have:
            op.add_column("user_accounts", sa.Column(column, kind, nullable=True))


def downgrade() -> None:
    for column, _ in COLUMNS:
        op.drop_column("user_accounts", column)
