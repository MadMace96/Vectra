"""Persist news-triggered card synergy observations."""
from alembic import op
import sqlalchemy as sa

revision = "0009_card_synergy_observations"
down_revision = "0008_research_candidates"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "card_synergy_observations",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("source_oracle_id", sa.String(36), sa.ForeignKey("card_oracle_profiles.oracle_id", ondelete="CASCADE"), nullable=False),
        sa.Column("candidate_oracle_id", sa.String(36), sa.ForeignKey("card_oracle_profiles.oracle_id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_event_hash", sa.String(64), sa.ForeignKey("market_news_events.url_hash", ondelete="CASCADE"), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("source_title", sa.String(700), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("score", sa.Numeric(8, 3), nullable=False),
        sa.Column("shared_themes", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("complementary_roles", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("methodology_version", sa.String(40), nullable=False, server_default="theme-role-heuristic-v1"),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("source_oracle_id", "candidate_oracle_id", "source_event_hash", name="uq_card_synergy_source_candidate_event"),
    )
    op.create_index("ix_card_synergy_source_oracle_id", "card_synergy_observations", ["source_oracle_id"])
    op.create_index("ix_card_synergy_candidate_oracle_id", "card_synergy_observations", ["candidate_oracle_id"])
    op.create_index("ix_card_synergy_source_event_hash", "card_synergy_observations", ["source_event_hash"])
    op.create_index("ix_card_synergy_first_seen_at", "card_synergy_observations", ["first_seen_at"])


def downgrade() -> None:
    op.drop_index("ix_card_synergy_first_seen_at", table_name="card_synergy_observations")
    op.drop_index("ix_card_synergy_source_event_hash", table_name="card_synergy_observations")
    op.drop_index("ix_card_synergy_candidate_oracle_id", table_name="card_synergy_observations")
    op.drop_index("ix_card_synergy_source_oracle_id", table_name="card_synergy_observations")
    op.drop_table("card_synergy_observations")
