"""Add speculation portfolio lots, transaction ledger, and store-credit wallet."""

from alembic import op
import sqlalchemy as sa

revision = "0007_speculation_portfolio"
down_revision = "0006_cardbase_refresh_scope"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "portfolio_lots",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("scryfall_id", sa.String(length=36), nullable=True),
        sa.Column("card_name", sa.String(length=300), nullable=False),
        sa.Column("set_code", sa.String(length=20), nullable=True),
        sa.Column("collector_number", sa.String(length=40), nullable=True),
        sa.Column("finish", sa.String(length=20), nullable=False, server_default="nonfoil"),
        sa.Column("quantity_acquired", sa.Integer(), nullable=False),
        sa.Column("quantity_remaining", sa.Integer(), nullable=False),
        sa.Column("acquired_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("acquisition_type", sa.String(length=24), nullable=False),
        sa.Column("cash_basis", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("credit_basis", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("cash_basis_remaining", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("credit_basis_remaining", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="open"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_portfolio_lots_scryfall_id", "portfolio_lots", ["scryfall_id"])
    op.create_index("ix_portfolio_lots_card_name", "portfolio_lots", ["card_name"])
    op.create_index("ix_portfolio_lots_card_status", "portfolio_lots", ["card_name", "status"])
    op.create_table(
        "portfolio_transactions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("transaction_type", sa.String(length=24), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("card_name", sa.String(length=300), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("lot_id", sa.Integer(), sa.ForeignKey("portfolio_lots.id", ondelete="SET NULL"), nullable=True),
        sa.Column("cash_amount", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("credit_amount", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("market_value", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("fee_amount", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("basis_cash", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("basis_credit", sa.Numeric(14, 2), nullable=False, server_default="0"),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
    )
    op.create_index("ix_portfolio_transactions_transaction_type", "portfolio_transactions", ["transaction_type"])
    op.create_table(
        "store_credit_entries",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("entry_type", sa.String(length=16), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column("transaction_id", sa.Integer(), sa.ForeignKey("portfolio_transactions.id", ondelete="SET NULL"), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("store_credit_entries")
    op.drop_index("ix_portfolio_transactions_transaction_type", table_name="portfolio_transactions")
    op.drop_table("portfolio_transactions")
    op.drop_index("ix_portfolio_lots_card_status", table_name="portfolio_lots")
    op.drop_index("ix_portfolio_lots_card_name", table_name="portfolio_lots")
    op.drop_index("ix_portfolio_lots_scryfall_id", table_name="portfolio_lots")
    op.drop_table("portfolio_lots")
