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
    Base.metadata.create_all(bind=bind)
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
