from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, JSON, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class TrackedPrinting(Base):
    __tablename__ = "tracked_printings"

    scryfall_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    set_code: Mapped[str | None] = mapped_column(String(20))
    collector_number: Mapped[str | None] = mapped_column(String(40))
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    scope: Mapped[str] = mapped_column(String(20), nullable=False, default="user", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    observations: Mapped[list["PriceObservation"]] = relationship(back_populates="printing", cascade="all, delete-orphan")


class PriceObservation(Base):
    __tablename__ = "price_observations"
    __table_args__ = (UniqueConstraint("scryfall_id", "observed_on", name="uq_price_printing_day"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scryfall_id: Mapped[str] = mapped_column(ForeignKey("tracked_printings.scryfall_id", ondelete="CASCADE"), nullable=False, index=True)
    observed_on: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    market_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    foil_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    etched_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    tcgplayer_product_id: Mapped[int | None] = mapped_column(Integer)
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default="scryfall")
    price_source: Mapped[str] = mapped_column(String(60), nullable=False, default="tcgplayer_reported")

    printing: Mapped[TrackedPrinting] = relationship(back_populates="observations")


class CardbaseImportJob(Base):
    """Durable progress record for a full background Cardbase import."""
    __tablename__ = "cardbase_import_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="running", index=True)
    days: Mapped[int] = mapped_column(Integer, nullable=False, default=183)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempted_printings: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_printings: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    imported_points: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(String(1000))
    scope_ids: Mapped[list[str] | None] = mapped_column(JSON)


class CardbaseWorkerLease(Base):
    """Cross-process lease for the single Cardbase import worker."""
    __tablename__ = "cardbase_worker_leases"

    lease_name: Mapped[str] = mapped_column(String(80), primary_key=True)
    owner_token: Mapped[str | None] = mapped_column(String(100))
    job_id: Mapped[int | None] = mapped_column(Integer)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class CardbaseImportState(Base):
    """Per-printing checkpoint for resumable Cardbase history imports."""
    __tablename__ = "cardbase_import_states"

    scryfall_id: Mapped[str] = mapped_column(ForeignKey("tracked_printings.scryfall_id", ondelete="CASCADE"), primary_key=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running", index=True)
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, index=True)
    imported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    history_begins: Mapped[date | None] = mapped_column(Date)
    as_of: Mapped[date | None] = mapped_column(Date)
    series_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    point_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(String(1000))


class ExternalPriceObservation(Base):
    """Raw third-party historical price point; not USD-normalized until units are verified."""
    __tablename__ = "external_price_observations"
    __table_args__ = (
        UniqueConstraint(
            "scryfall_id", "vendor", "finish", "price_type", "currency", "observed_on",
            name="uq_external_price_series_day",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scryfall_id: Mapped[str] = mapped_column(ForeignKey("tracked_printings.scryfall_id", ondelete="CASCADE"), nullable=False, index=True)
    vendor: Mapped[str] = mapped_column(String(40), nullable=False)
    finish: Mapped[str] = mapped_column(String(20), nullable=False)
    price_type: Mapped[str] = mapped_column(String(30), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    observed_on: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    raw_price: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default="cardbase")
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class NewsEvent(Base):
    """First-seen archive of research feed events for prospective catalyst evaluation."""
    __tablename__ = "market_news_events"

    url_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(700), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    category: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, index=True)
    matched_printings: Mapped[list[dict]] = mapped_column(JSON, nullable=False, default=list)
    match_type: Mapped[str] = mapped_column(String(40), nullable=False, default="no_collection_match")




class ForecastSnapshotRun(Base):
    """One idempotent daily capture of the visible forecast shortlist."""
    __tablename__ = "forecast_snapshot_runs"
    __table_args__ = (
        UniqueConstraint(
            "snapshot_date", "model_version", "horizon_days",
            name="uq_forecast_snapshot_run_date_model_horizon",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    snapshot_date: Mapped[date] = mapped_column(Date, nullable=False)
    model_version: Mapped[str] = mapped_column(String(60), nullable=False)
    horizon_days: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running")
    tracked_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    forecast_ready_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    snapshot_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    selection_policy: Mapped[str] = mapped_column(String(80), nullable=False)
    source_watermark: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(String(1000))
    selection_audit: Mapped[dict | None] = mapped_column(JSON)

    snapshots: Mapped[list["ForecastSnapshot"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )


class ForecastSnapshot(Base):
    """Immutable forecast output and compact input features for later evaluation."""
    __tablename__ = "forecast_snapshots"
    __table_args__ = (
        UniqueConstraint("run_id", "scryfall_id", name="uq_forecast_snapshot_run_printing"),
        Index("ix_forecast_snapshots_printing_date", "scryfall_id", "snapshot_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("forecast_snapshot_runs.id", ondelete="CASCADE"), nullable=False)
    scryfall_id: Mapped[str] = mapped_column(ForeignKey("tracked_printings.scryfall_id", ondelete="RESTRICT"), nullable=False)
    snapshot_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    as_of: Mapped[date] = mapped_column(Date, nullable=False)
    price_finish: Mapped[str | None] = mapped_column(String(20))
    latest_price: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    projected_price: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    projected_change_pct: Mapped[Decimal] = mapped_column(Numeric(8, 3), nullable=False)
    price_only_projected_change_pct: Mapped[Decimal | None] = mapped_column(Numeric(8, 3))
    news_catalyst_score: Mapped[Decimal | None] = mapped_column(Numeric(8, 3))
    confidence_pct: Mapped[int] = mapped_column(Integer, nullable=False)
    signal: Mapped[str] = mapped_column(String(30), nullable=False)
    input_watermark: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    feature_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    forecast_payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    run: Mapped[ForecastSnapshotRun] = relationship(back_populates="snapshots")


class IngestionRun(Base):
    __tablename__ = "market_ingestion_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running")
    tracked_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    missing_price_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(String(1000))
    audit_status: Mapped[str | None] = mapped_column(String(20))
    audit_summary: Mapped[dict | None] = mapped_column(JSON)
