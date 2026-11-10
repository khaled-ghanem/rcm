"""who sees what (docs/ARCHITECTURE.md, "Access model"): the organization's kind, the price book, subscriptions by branch with the
contract price, and each person's role in each service

Revision ID: 0023
Revises: 0022

Idempotent: on a fresh database 0001 already builds the current metadata (this table and these columns included).
"""

import sqlalchemy as sa
from alembic import op

from rcm.db.models import PlatformSetting

revision = "0023"
down_revision = "0022"

COLUMNS = (("tenants", "kind", sa.String(24), "hospital"), ("user_accounts", "service_roles", sa.JSON(), None),
           ("invitations", "service_roles", sa.JSON(), None), ("subscriptions", "sites_limit", sa.Integer(), None),
           ("subscriptions", "site_ids", sa.JSON(), None), ("subscriptions", "monthly_price", sa.Float(), None),
           ("subscriptions", "billing", sa.String(8), None))


def upgrade() -> None:
    bind = op.get_bind()
    if PlatformSetting.__tablename__ not in set(sa.inspect(bind).get_table_names()):
        PlatformSetting.__table__.create(bind)
    for table, column, kind, default in COLUMNS:
        if column not in {c["name"] for c in sa.inspect(bind).get_columns(table)}:
            op.add_column(table, sa.Column(column, kind, nullable=default is None,
                                           server_default=default))


def downgrade() -> None:
    for table, column, _, _ in COLUMNS:
        op.drop_column(table, column)
    op.drop_table(PlatformSetting.__tablename__)
