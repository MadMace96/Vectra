from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class PortfolioLot(Base):
    """An auditable acquisition lot; original and remaining basis are both preserved."""
    __tablename__ = "portfolio_lots"
    __table_args__ = (Index("ix_portfolio_lots_card_status", "card_name", "status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scryfall_id: Mapped[str | None] = mapped_column(String(36), index=True)
    card_name: Mapped[str] = mapped_column(String(300), nullable=False, index=True)
    set_code: Mapped[str | None] = mapped_column(String(20))
    collector_number: Mapped[str | None] = mapped_column(String(40))
    finish: Mapped[str] = mapped_column(String(20), nullable=False, default="nonfoil")
    quantity_acquired: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity_remaining: Mapped[int] = mapped_column(Integer, nullable=False)
    acquired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    acquisition_type: Mapped[str] = mapped_column(String(24), nullable=False, default="cash")
    cash_basis: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    credit_basis: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    cash_basis_remaining: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    credit_basis_remaining: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class PortfolioTransaction(Base):
    """Immutable transaction record for buys, exits, and card-for-card trades."""
    __tablename__ = "portfolio_transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    transaction_type: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    card_name: Mapped[str] = mapped_column(String(300), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    lot_id: Mapped[int | None] = mapped_column(ForeignKey("portfolio_lots.id", ondelete="SET NULL"))
    cash_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    credit_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    market_value: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    fee_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    basis_cash: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    basis_credit: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")


class StoreCreditEntry(Base):
    """Append-only wallet ledger. Balance is the sum of entries, never a mutable field."""
    __tablename__ = "store_credit_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    entry_type: Mapped[str] = mapped_column(String(16), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    transaction_id: Mapped[int | None] = mapped_column(ForeignKey("portfolio_transactions.id", ondelete="SET NULL"))
