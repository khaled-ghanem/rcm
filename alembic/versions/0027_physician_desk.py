"""The claims physician's desk (docs/services/recovery.md, "The claims physician's desk"): the treating doctors' directory and the
question links they answer without signing in, the criteria cards (with their versions and the payers' own
conditions), the physician's verdicts beside the clinical reviewer's, and each person's departments

Revision ID: 0027
Revises: 0026

Idempotent: on a fresh database 0001 already builds the current metadata (these tables and columns included).
"""

import sqlalchemy as sa
from alembic import op

from rcm.db.world_models import (
    Clinician,
    ClinicianLink,
    CriteriaCard,
    CriteriaCardVersion,
    PayerCriterion,
    ReviewerLabel,
)

revision = "0027"
down_revision = "0026"

TABLES = (Clinician, ClinicianLink, CriteriaCard, CriteriaCardVersion, PayerCriterion, ReviewerLabel)
COLUMNS = (("user_accounts", "departments", sa.JSON()),)


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    for model in TABLES:
        if model.__tablename__ not in tables:
            model.__table__.create(bind)
    for table, column, kind in COLUMNS:
        if column not in {c["name"] for c in sa.inspect(bind).get_columns(table)}:
            op.add_column(table, sa.Column(column, kind, nullable=True))


def downgrade() -> None:
    for table, column, _ in COLUMNS:
        op.drop_column(table, column)
    for model in reversed(TABLES):
        op.drop_table(model.__tablename__)
