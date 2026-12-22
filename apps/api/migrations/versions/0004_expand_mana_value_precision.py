"""Widen the production Oracle mana-value column to match the model."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0004_expand_mana_value_precision"
down_revision = "0003_oracle_supply_metrics"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "card_oracle_profiles" not in inspect(bind).get_table_names():
        return
    columns = {column["name"]: column for column in inspect(bind).get_columns("card_oracle_profiles")}
    column = columns.get("mana_value")
    if column is None:
        return
    column_type = column.get("type")
    precision = getattr(column_type, "precision", None)
    scale = getattr(column_type, "scale", None)
    if precision != 12 or scale != 3:
        op.alter_column(
            "card_oracle_profiles",
            "mana_value",
            existing_type=sa.Numeric(precision or 8, scale if scale is not None else 3),
            type_=sa.Numeric(12, 3),
        )


def downgrade() -> None:
    raise RuntimeError("Mana-value precision is widened to prevent ingestion overflow; use a forward migration.")
