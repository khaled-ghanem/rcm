"""knowledge base (payer settings, contracts, prices, clauses, regulations) and the claims world tables

Revision ID: 0008
Revises: 0007

Idempotent: on a fresh database 0001 already builds the current metadata (these tables included).
"""

import sqlalchemy as sa
from alembic import op

from rcm.db.world_models import (
    Claim,
    ClaimDecision,
    ClaimDocument,
    ClaimItem,
    Contract,
    ContractClause,
    ContractPrice,
    Member,
    PayerSetting,
    PriorAuthorization,
    RegulationSection,
)

revision = "0008"
down_revision = "0007"
TABLES = (PayerSetting, Contract, ContractPrice, ContractClause, RegulationSection, Member, PriorAuthorization, Claim,
          ClaimItem, ClaimDecision, ClaimDocument)


def upgrade() -> None:
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    for model in TABLES:
        if model.__tablename__ not in existing:
            model.__table__.create(bind)


def downgrade() -> None:
    for model in reversed(TABLES):
        op.drop_table(model.__tablename__)
