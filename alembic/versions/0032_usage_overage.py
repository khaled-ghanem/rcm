"""Record the lines an organization settles beyond its monthly plan (monthly volume decision, 2026-11-10).

Per-minute limits stay hard; past 100% of `monthly_limit` a request still succeeds and its lines beyond the plan are
kept in `api_usage_buckets.overage`; only past 105% is it refused. The same column is in `session.ADDED_COLUMNS`.
"""

import sqlalchemy as sa
from alembic import op

revision = "0032"
down_revision = "0031"


def upgrade() -> None:
    bind = op.get_bind()
    if "api_usage_buckets" in sa.inspect(bind).get_table_names():
        if "overage" not in {c["name"] for c in sa.inspect(bind).get_columns("api_usage_buckets")}:
            op.add_column("api_usage_buckets", sa.Column("overage", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    op.drop_column("api_usage_buckets", "overage")
