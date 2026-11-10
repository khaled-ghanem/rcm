"""Whether a tenant holds a synthetic world: synthetic and real data never mix in one tenant (AGENTS.md).

In the kernel because the shared code asks it too (the operations report, product activation, privacy): a tenant's
origins are read from the tables this database holds, so a single-service database (RCM_SCHEMA_SCOPE=profile) works.
"""

from __future__ import annotations

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from rcm.db.world_models import (
    ORIGIN_SYNTHETIC,
    Claim,
    ClaimDocument,
    Contract,
    Member,
    PayerSetting,
    PriorAuthorization,
    RegulationSection,
)

TENANT_TABLES = (PayerSetting, Contract, Member, PriorAuthorization, Claim, ClaimDocument)


def present(db: Session, model) -> bool:
    """Whether this database holds the table: a single-service database holds only its own (RCM_SCHEMA_SCOPE)."""
    return inspect(db.get_bind()).has_table(model.__tablename__)


def origins(db: Session, tenant_id: str) -> set[str]:
    found: set[str] = set()
    for model in TENANT_TABLES:
        if present(db, model):
            found |= set(db.scalars(select(model.origin).where(model.tenant_id == tenant_id).distinct()))
    found |= set(db.scalars(select(RegulationSection.origin).where(RegulationSection.tenant_id == tenant_id).distinct()))
    return found


def is_sandbox(db: Session, tenant_id: str) -> bool:
    return ORIGIN_SYNTHETIC in origins(db, tenant_id)
