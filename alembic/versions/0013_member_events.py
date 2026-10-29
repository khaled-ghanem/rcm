"""member_events: (HMAC member, service, date, HMAC request) per tenant, for cross-request rules

Revision ID: 0013
Revises: 0012

Idempotent: on a fresh database 0001 already builds the current metadata (this table included).
"""

import sqlalchemy as sa
from alembic import op

from rcm.db.models import MemberEvent

revision = "0013"
down_revision = "0012"


def upgrade() -> None:
    if MemberEvent.__tablename__ not in set(sa.inspect(op.get_bind()).get_table_names()):
        MemberEvent.__table__.create(op.get_bind())


def downgrade() -> None:
    op.drop_table(MemberEvent.__tablename__)
