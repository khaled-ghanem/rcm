"""subscriptions: services per tenant with dates (owner console), sent reminders, and per-person services

Revision ID: 0017
Revises: 0016

Idempotent: on a fresh database 0001 already builds the current metadata (these tables and columns included).
"""

import sqlalchemy as sa
from alembic import op

from rcm.db.models import Subscription, SubscriptionNotice

revision = "0017"
down_revision = "0016"


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    for model in (Subscription, SubscriptionNotice):
        if model.__tablename__ not in tables:
            model.__table__.create(bind)
    columns = {c["name"] for c in sa.inspect(bind).get_columns("user_accounts")}
    if "email" not in columns:
        op.add_column("user_accounts", sa.Column("email", sa.String(200), nullable=True))
    if "services" not in columns:
        op.add_column("user_accounts", sa.Column("services", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("user_accounts", "services")
    op.drop_column("user_accounts", "email")
    op.drop_table(SubscriptionNotice.__tablename__)
    op.drop_table(Subscription.__tablename__)
