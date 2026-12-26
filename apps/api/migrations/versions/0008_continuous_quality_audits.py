"""Persist continuous ingestion and shortlist quality audits."""

from alembic import op
import sqlalchemy as sa

revision = "0008_continuous_quality_audits"
down_revision = "0007_speculation_portfolio"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Fresh bootstrap and legacy adoption can create current metadata before
    # Alembic reaches this revision. Make the additive revision idempotent.
    inspector = sa.inspect(op.get_bind())
    ingestion_columns = {column["name"] for column in inspector.get_columns("market_ingestion_runs")}
    snapshot_columns = {column["name"] for column in inspector.get_columns("forecast_snapshot_runs")}
    if "audit_status" not in ingestion_columns:
        op.add_column("market_ingestion_runs", sa.Column("audit_status", sa.String(length=20), nullable=True))
    if "audit_summary" not in ingestion_columns:
        op.add_column("market_ingestion_runs", sa.Column("audit_summary", sa.JSON(), nullable=True))
    if "selection_audit" not in snapshot_columns:
        op.add_column("forecast_snapshot_runs", sa.Column("selection_audit", sa.JSON(), nullable=True))


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    ingestion_columns = {column["name"] for column in inspector.get_columns("market_ingestion_runs")}
    snapshot_columns = {column["name"] for column in inspector.get_columns("forecast_snapshot_runs")}
    if "selection_audit" in snapshot_columns:
        op.drop_column("forecast_snapshot_runs", "selection_audit")
    if "audit_summary" in ingestion_columns:
        op.drop_column("market_ingestion_runs", "audit_summary")
    if "audit_status" in ingestion_columns:
        op.drop_column("market_ingestion_runs", "audit_status")
