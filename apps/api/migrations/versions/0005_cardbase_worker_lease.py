"""Add a database-backed lease for Cardbase workers."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0005_cardbase_worker_lease"
down_revision = "0004_expand_mana_value_precision"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "cardbase_worker_leases" in inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "cardbase_worker_leases",
        sa.Column("lease_name", sa.String(length=80), primary_key=True),
        sa.Column("owner_token", sa.String(length=100), nullable=True),
        sa.Column("job_id", sa.Integer(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_cardbase_worker_leases_expires_at", "cardbase_worker_leases", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_cardbase_worker_leases_expires_at", table_name="cardbase_worker_leases")
    op.drop_table("cardbase_worker_leases")
