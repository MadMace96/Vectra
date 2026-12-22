from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class CardMarketDriverObservation(Base):
    """Timestamped evidence for distinct play, collector, fandom and supply drivers."""
    __tablename__ = "card_market_driver_observations"
    __table_args__ = (
        UniqueConstraint("provider", "provider_observation_id", name="uq_card_driver_provider_observation"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    oracle_id: Mapped[str | None] = mapped_column(String(36), index=True)
    scryfall_id: Mapped[str | None] = mapped_column(String(36), index=True)
    card_name: Mapped[str] = mapped_column(String(300), nullable=False, index=True)
    dimension: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    signal_type: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(80), nullable=False)
    provider_observation_id: Mapped[str] = mapped_column(String(180), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    metric_name: Mapped[str] = mapped_column(String(100), nullable=False)
    metric_value: Mapped[float | None] = mapped_column(Numeric(18, 6))
    metric_unit: Mapped[str | None] = mapped_column(String(40))
    normalized_score: Mapped[float | None] = mapped_column(Numeric(8, 5))
    confidence: Mapped[float | None] = mapped_column(Numeric(6, 5))
    source_url: Mapped[str | None] = mapped_column(Text)
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
