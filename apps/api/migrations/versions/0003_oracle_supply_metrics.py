"""Add Oracle-level demand and verified printing supply fields."""

from alembic import op
import sqlalchemy as sa

revision = "0003_oracle_supply_metrics"
down_revision = "0002_forecast_snapshots"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("card_oracle_profiles", sa.Column("edhrec_rank", sa.Integer(), nullable=True))
    op.add_column("card_oracle_profiles", sa.Column("printings_count", sa.Integer(), nullable=True))
    op.add_column("card_oracle_profiles", sa.Column("recent_printings_365d", sa.Integer(), nullable=True))
    op.add_column("card_oracle_profiles", sa.Column("supply_checked_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    raise RuntimeError("Supply evidence is retained; use a forward migration instead of removing these columns.")
