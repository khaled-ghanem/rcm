"""signing in with the hospital's own accounts (docs/ARCHITECTURE.md, "Tenants and branches"): the connection and the sign-ins under way

Revision ID: 0021
Revises: 0020

Idempotent: on a fresh database 0001 already builds the current metadata (these tables included).
"""

import sqlalchemy as sa
from alembic import op

from rcm.db.models import SsoConnection, SsoLogin

revision = "0021"
down_revision = "0020"


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    for model in (SsoConnection, SsoLogin):
        if model.__tablename__ not in tables:
            model.__table__.create(bind)


def downgrade() -> None:
    op.drop_table("sso_logins")
    op.drop_table("sso_connections")
