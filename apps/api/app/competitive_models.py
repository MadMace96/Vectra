from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class CompetitiveEvent(Base):
    __tablename__ = "competitive_events"
    __table_args__ = (UniqueConstraint("provider", "provider_event_id", name="uq_competitive_provider_event"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default="topdeck")
    provider_event_id: Mapped[str] = mapped_column(String(160), nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    game: Mapped[str] = mapped_column(String(80), nullable=False, default="Magic: The Gathering")
    format: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    participant_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    top_cut_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source_url: Mapped[str | None] = mapped_column(Text)
    decks: Mapped[list["CompetitiveDeck"]] = relationship(back_populates="event", cascade="all, delete-orphan")


class CompetitiveDeck(Base):
    __tablename__ = "competitive_decks"
    __table_args__ = (UniqueConstraint("event_id", "deck_key", name="uq_competitive_event_deck_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("competitive_events.id", ondelete="CASCADE"), nullable=False, index=True)
    deck_key: Mapped[str] = mapped_column(String(64), nullable=False)
    standing: Mapped[int | None] = mapped_column(Integer)
    wins: Mapped[int | None] = mapped_column(Integer)
    draws: Mapped[int | None] = mapped_column(Integer)
    losses: Mapped[int | None] = mapped_column(Integer)
    win_rate: Mapped[float | None] = mapped_column(Numeric(7, 5))
    archetype: Mapped[str | None] = mapped_column(String(160))
    commander: Mapped[str | None] = mapped_column(String(300))
    decklist_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    event: Mapped[CompetitiveEvent] = relationship(back_populates="decks")
    cards: Mapped[list["CompetitiveDeckCard"]] = relationship(back_populates="deck", cascade="all, delete-orphan")


class CompetitiveDeckCard(Base):
    __tablename__ = "competitive_deck_cards"
    __table_args__ = (UniqueConstraint("deck_id", "board", "card_name_key", name="uq_competitive_deck_card"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    deck_id: Mapped[int] = mapped_column(ForeignKey("competitive_decks.id", ondelete="CASCADE"), nullable=False, index=True)
    card_name: Mapped[str] = mapped_column(String(300), nullable=False)
    card_name_key: Mapped[str] = mapped_column(String(300), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    board: Mapped[str] = mapped_column(String(24), nullable=False, default="mainboard")
    deck: Mapped[CompetitiveDeck] = relationship(back_populates="cards")
