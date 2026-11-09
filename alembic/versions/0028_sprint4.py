"""Denial Recovery sprint 4: the conversation with the agent about a package and the organization's style guide
(backlog 16), the payers' tables of benefits (C20), and the work-time events (C12, C47)

Revision ID: 0028
Revises: 0027

Idempotent: on a fresh database 0001 already builds the current metadata (these tables included).
"""

import sqlalchemy as sa
from alembic import op

from rcm.db.world_models import BenefitTable, RecoveryChat, StyleGuide, WorkEvent

revision = "0028"
down_revision = "0027"

TABLES = (RecoveryChat, StyleGuide, BenefitTable, WorkEvent)


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    for model in TABLES:
        if model.__tablename__ not in tables:
            model.__table__.create(bind)


def downgrade() -> None:
    for model in reversed(TABLES):
        op.drop_table(model.__tablename__)
