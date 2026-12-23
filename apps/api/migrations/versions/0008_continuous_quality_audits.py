"""Persist continuous ingestion and shortlist quality audits."""

from alembic import op
import sqlalchemy as sa

revision = "0008_continuous_quality_audits"
down_revision = "0007_speculation_portfolio"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("market_ingestion_runs", sa.Column("audit_status", sa.String(length=20), nullable=True))
    op.add_column("market_ingestion_runs", sa.Column("audit_summary", sa.JSON(), nullable=True))
    op.add_column("forecast_snapshot_runs", sa.Column("selection_audit", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("forecast_snapshot_runs", "selection_audit")
    op.drop_column("market_ingestion_runs", "audit_summary")
    op.drop_column("market_ingestion_runs", "audit_status")
