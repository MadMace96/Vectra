"""Add source-backed market research candidates."""
from alembic import op
import sqlalchemy as sa

revision = "0008_research_candidates"
down_revision = "0007_speculation_portfolio"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_research_candidates",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("candidate_key", sa.String(180), nullable=False, unique=True),
        sa.Column("scryfall_id", sa.String(36), sa.ForeignKey("tracked_printings.scryfall_id", ondelete="SET NULL"), nullable=True),
        sa.Column("oracle_id", sa.String(36), nullable=True, index=True),
        sa.Column("card_name", sa.String(300), nullable=False, index=True),
        sa.Column("set_code", sa.String(20), nullable=True),
        sa.Column("collector_number", sa.String(40), nullable=True),
        sa.Column("finish", sa.String(20), nullable=True),
        sa.Column("market_segment", sa.String(24), nullable=False, server_default="ordinary"),
        sa.Column("direction", sa.String(16), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="research"),
        sa.Column("score", sa.Numeric(8, 3), nullable=False, server_default="0"),
        sa.Column("confidence", sa.Numeric(6, 2), nullable=True),
        sa.Column("current_price", sa.Numeric(14, 4), nullable=True),
        sa.Column("previous_price", sa.Numeric(14, 4), nullable=True),
        sa.Column("price_metric", sa.String(80), nullable=True),
        sa.Column("price_currency", sa.String(8), nullable=False, server_default="USD"),
        sa.Column("price_as_of", sa.DateTime(timezone=True), nullable=True),
        sa.Column("catalyst", sa.Text(), nullable=False, server_default=""),
        sa.Column("thesis", sa.Text(), nullable=False, server_default=""),
        sa.Column("risk_notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("evidence", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("quality_flags", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("source_provider", sa.String(80), nullable=False),
        sa.Column("source_observation_id", sa.String(180), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("is_provisional", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_research_candidates_direction_status_score", "market_research_candidates", ["direction", "status", "score"])
    op.create_index("ix_research_candidates_segment_direction", "market_research_candidates", ["market_segment", "direction"])


def downgrade() -> None:
    op.drop_index("ix_research_candidates_segment_direction", table_name="market_research_candidates")
    op.drop_index("ix_research_candidates_direction_status_score", table_name="market_research_candidates")
    op.drop_table("market_research_candidates")
