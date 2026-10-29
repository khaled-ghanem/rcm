"""demo_invites: demo keys the admin gives a prospect after the introductory meeting (HMAC of the key only)

Revision ID: 0016
Revises: 0015

Idempotent: on a fresh database 0001 already builds the current metadata (this table included).
"""

import sqlalchemy as sa
from alembic import op

from rcm.db.models import DemoInvite

revision = "0016"
down_revision = "0015"


def upgrade() -> None:
    if DemoInvite.__tablename__ not in set(sa.inspect(op.get_bind()).get_table_names()):
        DemoInvite.__table__.create(op.get_bind())


def downgrade() -> None:
    op.drop_table(DemoInvite.__tablename__)
