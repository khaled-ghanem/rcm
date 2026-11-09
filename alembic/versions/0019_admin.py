"""administration (docs/ARCHITECTURE.md): branches, invitations, support sessions, training runs; people and
keys per branch; audit details

Revision ID: 0019
Revises: 0018

Idempotent: on a fresh database 0001 already builds the current metadata (these tables and columns included).
"""

import sqlalchemy as sa
from alembic import op

from rcm.db.models import Invitation, Site, SupportSession, TrainingRun

revision = "0019"
down_revision = "0018"

COLUMNS = (("user_accounts", "sites", sa.JSON()), ("api_keys", "site_id", sa.Integer()), ("audit_log", "detail", sa.JSON()))


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    for model in (Site, Invitation, SupportSession, TrainingRun):
        if model.__tablename__ not in tables:
            model.__table__.create(bind)
    for table, column, kind in COLUMNS:
        if column not in {c["name"] for c in sa.inspect(bind).get_columns(table)}:
            op.add_column(table, sa.Column(column, kind, nullable=True))


def downgrade() -> None:
    for table, column, _ in COLUMNS:
        op.drop_column(table, column)
    for model in (TrainingRun, SupportSession, Invitation, Site):
        op.drop_table(model.__tablename__)
