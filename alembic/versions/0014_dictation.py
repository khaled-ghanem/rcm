"""clinical_dictation_encounters and dictation_samples: the dictation product's encounters and measuring set

Revision ID: 0014
Revises: 0013

Idempotent: on a fresh database 0001 already builds the current metadata (these tables included).
"""

import sqlalchemy as sa
from alembic import op

from rcm.db.dictation_models import ClinicalDictationEncounter, DictationSample

revision = "0014"
down_revision = "0013"
TABLES = (ClinicalDictationEncounter, DictationSample)


def upgrade() -> None:
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    for table in TABLES:
        if table.__tablename__ not in existing:
            table.__table__.create(op.get_bind())


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table.__tablename__)
