"""Create immutable daily forecast snapshot tables."""

from alembic import op
import sqlalchemy as sa

revision = "0002_forecast_snapshots"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "forecast_snapshot_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("snapshot_date", sa.Date(), nullable=False),
        sa.Column("model_version", sa.String(length=60), nullable=False),
        sa.Column("horizon_days", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("tracked_count", sa.Integer(), nullable=False),
        sa.Column("forecast_ready_count", sa.Integer(), nullable=False),
        sa.Column("snapshot_count", sa.Integer(), nullable=False),
        sa.Column("selection_policy", sa.String(length=80), nullable=False),
        sa.Column("source_watermark", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.String(length=1000), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "snapshot_date", "model_version", "horizon_days",
            name="uq_forecast_snapshot_run_date_model_horizon",
        ),
    )
    op.create_table(
        "forecast_snapshots",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("scryfall_id", sa.String(length=36), nullable=False),
        sa.Column("snapshot_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("price_finish", sa.String(length=20), nullable=True),
        sa.Column("latest_price", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("projected_price", sa.Numeric(precision=14, scale=4), nullable=False),
        sa.Column("projected_change_pct", sa.Numeric(precision=8, scale=3), nullable=False),
        sa.Column("price_only_projected_change_pct", sa.Numeric(precision=8, scale=3), nullable=True),
        sa.Column("news_catalyst_score", sa.Numeric(precision=8, scale=3), nullable=True),
        sa.Column("confidence_pct", sa.Integer(), nullable=False),
        sa.Column("signal", sa.String(length=30), nullable=False),
        sa.Column("input_watermark", sa.DateTime(timezone=True), nullable=True),
        sa.Column("feature_snapshot", sa.JSON(), nullable=False),
        sa.Column("forecast_payload", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["forecast_snapshot_runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["scryfall_id"], ["tracked_printings.scryfall_id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", "scryfall_id", name="uq_forecast_snapshot_run_printing"),
    )
    op.create_index(
        "ix_forecast_snapshots_printing_date",
        "forecast_snapshots",
        ["scryfall_id", "snapshot_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_forecast_snapshots_printing_date", table_name="forecast_snapshots")
    op.drop_table("forecast_snapshots")
    op.drop_table("forecast_snapshot_runs")
