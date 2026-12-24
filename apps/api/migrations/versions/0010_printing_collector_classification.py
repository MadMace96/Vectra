"""Add exact-printing collector classification metadata."""
from alembic import op
import sqlalchemy as sa

revision = "0010_printing_collector_classification"
down_revision = "0009_card_synergy_observations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("card_printing_profiles", sa.Column("reserved_list", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("card_printing_profiles", sa.Column("is_serialized", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("card_printing_profiles", sa.Column("collector_segment", sa.String(24), nullable=False, server_default="ordinary"))
    op.add_column("card_printing_profiles", sa.Column("collector_reasons", sa.JSON(), nullable=False, server_default=sa.text("'[]'")))


def downgrade() -> None:
    op.drop_column("card_printing_profiles", "collector_reasons")
    op.drop_column("card_printing_profiles", "collector_segment")
    op.drop_column("card_printing_profiles", "is_serialized")
    op.drop_column("card_printing_profiles", "reserved_list")
