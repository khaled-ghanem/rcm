"""user_accounts: people who sign in to the web app (scrypt password hashes only)

Revision ID: 0015
Revises: 0014

Idempotent: on a fresh database 0001 already builds the current metadata (this table included).
"""

import sqlalchemy as sa
from alembic import op

from rcm.db.models import UserAccount

revision = "0015"
down_revision = "0014"


def upgrade() -> None:
    if UserAccount.__tablename__ not in set(sa.inspect(op.get_bind()).get_table_names()):
        UserAccount.__table__.create(op.get_bind())


def downgrade() -> None:
    op.drop_table(UserAccount.__tablename__)
