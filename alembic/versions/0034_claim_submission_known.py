"""Say when a claim's submission date is only a stand-in (2026-11-12).

A hospital's rejections sheet often has no submission date; `claims.submitted_on` then holds the service date so the
column stays filled. `submission_known` is false for such a claim, and nothing is said about when it was filed (a
late-submission denial goes to a person instead of an appeal that states a date nobody gave). Existing rows keep
true: their dates came from a sheet column or from the synthetic world. The same column is in
`session.ADDED_COLUMNS`.
"""

import sqlalchemy as sa
from alembic import op

revision = "0034"
down_revision = "0033"


def upgrade() -> None:
    bind = op.get_bind()
    if "claims" in sa.inspect(bind).get_table_names():
        if "submission_known" not in {c["name"] for c in sa.inspect(bind).get_columns("claims")}:
            op.add_column("claims", sa.Column("submission_known", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    op.drop_column("claims", "submission_known")
