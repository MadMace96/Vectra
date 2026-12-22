from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, JSON, Numeric, String, Text, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class CardMarketDriverObservation(Base):
    """Timestamped, source-attributed evidence for an independent market driver."""
    __tablename__ = "card_market_driver_observations"
    __table_args__ = (
        UniqueConstraint("provider", "provider_observation_id", "target_key", name="uq_market_driver_provider_observation"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    oracle_id: Mapped[str | None] = mapped_column(String(36), index=True)
    scryfall_id: Mapped[str | None] = mapped_column(String(36), index=True)
    target_key: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    card_name: Mapped[str] = mapped_column(String(300), nullable=False)
    dimension: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    signal_type: Mapped[str] = mapped_column(String(80), nullable=False)
    provider: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    provider_observation_id: Mapped[str] = mapped_column(String(180), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    metric_name: Mapped[str] = mapped_column(String(80), nullable=False)
    metric_value: Mapped[float] = mapped_column(Numeric(18, 6), nullable=False)
    metric_unit: Mapped[str] = mapped_column(String(40), nullable=False)
    normalized_score: Mapped[float | None] = mapped_column(Numeric(7, 5))
    confidence: Mapped[float] = mapped_column(Numeric(7, 5), nullable=False, default=0.5)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
