"""Baseline the existing Vectra schema under Alembic.

This first revision adopts the schema already created by earlier application
versions. It is intentionally non-destructive and safe for existing databases.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing deployments already have most or all of these tables. On a new
    # database this creates the current model set; on existing databases it
    # creates only missing tables and leaves existing data untouched.
    from app.database import Base
    import app.models  # noqa: F401
    import app.competitive_models  # noqa: F401
    import app.card_intelligence_models  # noqa: F401
    import app.market_driver_models  # noqa: F401

    bind = op.get_bind()
    # Pin this list to the schema that existed when the baseline was authored.
    # New tables must arrive through later Alembic revisions; otherwise a fresh
    # install would have them created here before their own migration runs.
    baseline_table_names = (
        "tracked_printings",
        "price_observations",
        "cardbase_import_jobs",
        "cardbase_import_states",
        "external_price_observations",
        "market_news_events",
        "market_ingestion_runs",
        "competitive_events",
        "competitive_decks",
        "competitive_deck_cards",
        "card_oracle_profiles",
        "card_printing_profiles",
        "card_oracle_snapshots",
        "card_collectible_profiles",
        "card_cultural_signals",
        "card_market_driver_observations",
    )
    missing_models = [name for name in baseline_table_names if name not in Base.metadata.tables]
    if missing_models:
        raise RuntimeError(f"Baseline models are missing: {', '.join(missing_models)}")
    baseline_tables = [Base.metadata.tables[name] for name in baseline_table_names]
    Base.metadata.create_all(bind=bind, tables=baseline_tables)
    inspector = inspect(bind)
    tables = set(inspector.get_table_names())

    # Preserve the two additive schema fixes previously applied at startup.
    if "tracked_printings" in tables:
        columns = {column["name"] for column in inspector.get_columns("tracked_printings")}
        if "scope" not in columns:
            op.add_column(
                "tracked_printings",
                sa.Column("scope", sa.String(length=20), nullable=False, server_default=sa.text("'user'")),
            )
        indexes = {index["name"] for index in inspect(bind).get_indexes("tracked_printings")}
        if "ix_tracked_printings_scope" not in indexes:
            op.create_index("ix_tracked_printings_scope", "tracked_printings", ["scope"], unique=False)

    if bind.dialect.name == "postgresql" and "card_oracle_profiles" in tables:
        oracle_columns = {
            column["name"]: column
            for column in inspect(bind).get_columns("card_oracle_profiles")
        }
        mana_value_type = oracle_columns.get("mana_value", {}).get("type")
        if getattr(mana_value_type, "precision", None) == 8 and getattr(mana_value_type, "scale", None) == 3:
            op.alter_column(
                "card_oracle_profiles",
                "mana_value",
                existing_type=sa.Numeric(8, 3),
                type_=sa.Numeric(12, 3),
            )


def downgrade() -> None:
    # This is an adoption baseline, not a schema creation revision. Reversing
    # it by dropping tables would destroy data, so it intentionally has no
    # downgrade operation.
    pass
