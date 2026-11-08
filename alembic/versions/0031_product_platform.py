"""Add licensed API usage, operational evidence, workspaces and privacy workflows.

The operator database has an independent, scoped bootstrap; do not run the clinical migration chain against it.
"""

import sqlalchemy as sa
from alembic import op

from rcm.db.models import Base
from rcm.platform.metering import models as metering_models  # noqa: F401
from rcm.platform.operations import models as operations_models  # noqa: F401
from rcm.platform.privacy import models as privacy_models  # noqa: F401
from rcm.platform.workspaces import models as workspace_models  # noqa: F401

revision = "0031"
down_revision = "0030"


def upgrade() -> None:
    bind = op.get_bind()
    columns = {c["name"] for c in sa.inspect(bind).get_columns("api_keys")}
    for name, kind in (("services", sa.JSON()), ("expires_at", sa.DateTime(timezone=True)),
                       ("provider_id", sa.String(100))):
        if name not in columns:
            op.add_column("api_keys", sa.Column(name, kind, nullable=True))
    if "scored_lines" in sa.inspect(bind).get_table_names():
        if "member_key" not in {c["name"] for c in sa.inspect(bind).get_columns("scored_lines")}:
            op.add_column("scored_lines", sa.Column("member_key", sa.String(64), nullable=True))
        if "ix_scored_lines_tenant_member" not in {i["name"] for i in sa.inspect(bind).get_indexes("scored_lines")}:
            op.create_index("ix_scored_lines_tenant_member", "scored_lines", ["tenant_id", "member_key"])
    prefixes = ("api_usage_", "operations_", "privacy_")
    names = {"organization_data_policies", "workspace_owners", "runtime_request_metrics", "product_activations"}
    tables = [t for t in Base.metadata.sorted_tables if t.name in names or t.name.startswith(prefixes)]
    Base.metadata.create_all(bind, tables=tables)


def downgrade() -> None:
    raise RuntimeError("Retain usage, financial and privacy evidence. Restore the reviewed pre-release backup to roll back.")
