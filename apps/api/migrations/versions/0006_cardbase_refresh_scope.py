"""Persist bounded Cardbase candidate refresh scope."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0006_cardbase_refresh_scope"
down_revision = "0005_cardbase_worker_lease"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {column["name"] for column in inspect(op.get_bind()).get_columns("cardbase_import_jobs")}
    if "scope_ids" not in columns:
        op.add_column("cardbase_import_jobs", sa.Column("scope_ids", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("cardbase_import_jobs", "scope_ids")
