"""Add Oracle-level demand and verified printing supply fields."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0003_oracle_supply_metrics"
down_revision = "0002_forecast_snapshots"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Fresh test databases may already have current metadata-created columns;
    # existing production databases receive only the missing additive columns.
    columns = {column["name"] for column in inspect(op.get_bind()).get_columns("card_oracle_profiles")}
    additions = (
        ("edhrec_rank", sa.Integer()),
        ("printings_count", sa.Integer()),
        ("recent_printings_365d", sa.Integer()),
        ("supply_checked_at", sa.DateTime(timezone=True)),
    )
    for name, column_type in additions:
        if name not in columns:
            op.add_column("card_oracle_profiles", sa.Column(name, column_type, nullable=True))


def downgrade() -> None:
    raise RuntimeError("Supply evidence is retained; use a forward migration instead of removing these columns.")
