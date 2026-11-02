"""auth_grants (staying signed in, trusted browsers) and the indexes the busiest queries filter on

Revision ID: 0025
Revises: 0024

Idempotent: on a fresh database 0001 already builds the current metadata (this table included); the indexes use
IF NOT EXISTS (rcm.db.session.ADDED_INDEXES, also applied at start for databases made without alembic).
"""

import sqlalchemy as sa
from alembic import op

from rcm.db.models import AuthGrant
from rcm.db.session import ADDED_INDEXES

revision = "0025"
down_revision = "0024"


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if AuthGrant.__tablename__ not in tables:
        AuthGrant.__table__.create(bind)
    for name, table, columns in ADDED_INDEXES:
        if table in tables:
            op.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {table} ({', '.join(columns)})")


def downgrade() -> None:
    for name, _table, _columns in ADDED_INDEXES:
        op.execute(f"DROP INDEX IF EXISTS {name}")
    op.drop_table(AuthGrant.__tablename__)
