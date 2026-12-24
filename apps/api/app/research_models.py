from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, JSON, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class MarketResearchCandidate(Base):
    """A source-attributed lead, deliberately distinct from a model forecast."""
    __tablename__ = "market_research_candidates"
    __table_args__ = (
        Index("ix_research_candidates_direction_status_score", "direction", "status", "score"),
        Index("ix_research_candidates_segment_direction", "market_segment", "direction"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    candidate_key: Mapped[str] = mapped_column(String(180), unique=True, nullable=False)
    scryfall_id: Mapped[str | None] = mapped_column(ForeignKey("tracked_printings.scryfall_id", ondelete="SET NULL"))
    oracle_id: Mapped[str | None] = mapped_column(String(36), index=True)
    card_name: Mapped[str] = mapped_column(String(300), nullable=False, index=True)
    set_code: Mapped[str | None] = mapped_column(String(20))
    collector_number: Mapped[str | None] = mapped_column(String(40))
    finish: Mapped[str | None] = mapped_column(String(20))
    market_segment: Mapped[str] = mapped_column(String(24), nullable=False, default="ordinary")
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="research")
    score: Mapped[float] = mapped_column(Numeric(8, 3), nullable=False, default=0)
    confidence: Mapped[float | None] = mapped_column(Numeric(6, 2))
    current_price: Mapped[float | None] = mapped_column(Numeric(14, 4))
    previous_price: Mapped[float | None] = mapped_column(Numeric(14, 4))
    price_metric: Mapped[str | None] = mapped_column(String(80))
    price_currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    price_as_of: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    catalyst: Mapped[str] = mapped_column(Text, nullable=False, default="")
    thesis: Mapped[str] = mapped_column(Text, nullable=False, default="")
    risk_notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    evidence: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    quality_flags: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    source_provider: Mapped[str] = mapped_column(String(80), nullable=False)
    source_observation_id: Mapped[str] = mapped_column(String(180), nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text)
    is_provisional: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    last_evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
