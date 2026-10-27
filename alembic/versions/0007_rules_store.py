"""rules, rule_versions and rule_events

Revision ID: 0007
Revises: 0006

Idempotent: on a fresh database 0001 already builds the current metadata (these tables included).
"""

import sqlalchemy as sa
from alembic import op

from rcm.db.models import RuleEventRecord, RuleRecord, RuleVersionRecord

revision = "0007"
down_revision = "0006"


def upgrade() -> None:
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    for table in (RuleRecord.__table__, RuleVersionRecord.__table__, RuleEventRecord.__table__):
        if table.name not in existing:
            table.create(bind)


def downgrade() -> None:
    op.drop_table("rule_events")
    op.drop_table("rule_versions")
    op.drop_table("rules")
