from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, JSON, Numeric, String, Text, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class CardOracleProfile(Base):
    """Gameplay identity shared across printings of the same Oracle card."""
    __tablename__ = "card_oracle_profiles"

    oracle_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(300), nullable=False, index=True)
    mana_cost: Mapped[str | None] = mapped_column(String(120))
    mana_value: Mapped[float | None] = mapped_column(Numeric(12, 3))
    type_line: Mapped[str | None] = mapped_column(String(300))
    oracle_text: Mapped[str | None] = mapped_column(Text)
    colors: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    color_identity: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    keywords: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    legalities: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    produced_mana: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    mechanical_roles: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    role_version: Mapped[str] = mapped_column(String(40), nullable=False, default="oracle-text-rules-v1")
    reserved_list: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    edhrec_rank: Mapped[int | None] = mapped_column(Integer)
    printings_count: Mapped[int | None] = mapped_column(Integer)
    recent_printings_365d: Mapped[int | None] = mapped_column(Integer)
    supply_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    printings: Mapped[list["CardPrintingProfile"]] = relationship(back_populates="oracle_profile")


class CardPrintingProfile(Base):
    """Printing-specific supply, release, finish and collector metadata."""
    __tablename__ = "card_printing_profiles"

    scryfall_id: Mapped[str] = mapped_column(ForeignKey("tracked_printings.scryfall_id", ondelete="CASCADE"), primary_key=True)
    oracle_id: Mapped[str | None] = mapped_column(ForeignKey("card_oracle_profiles.oracle_id", ondelete="SET NULL"), index=True)
    set_code: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    set_name: Mapped[str | None] = mapped_column(String(120))
    collector_number: Mapped[str | None] = mapped_column(String(40))
    rarity: Mapped[str | None] = mapped_column(String(24))
    released_at: Mapped[date | None] = mapped_column(Date, index=True)
    finishes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    reprint: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    promo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    digital: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    language: Mapped[str | None] = mapped_column(String(12))
    frame_effects: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    reserved_list: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_serialized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    collector_segment: Mapped[str] = mapped_column(String(24), nullable=False, default="ordinary")
    collector_reasons: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    oracle_profile: Mapped[CardOracleProfile | None] = relationship(back_populates="printings")



class CardOracleSnapshot(Base):
    """Append-only snapshots preserve Oracle text, roles and legality as observed."""
    __tablename__ = "card_oracle_snapshots"
    __table_args__ = (UniqueConstraint("oracle_id", "profile_hash", "captured_at", name="uq_card_oracle_snapshot_version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    oracle_id: Mapped[str] = mapped_column(ForeignKey("card_oracle_profiles.oracle_id", ondelete="CASCADE"), nullable=False, index=True)
    profile_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, index=True)
    snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)



class CardCollectibleProfile(Base):
    """Printing-level collector attributes; these describe appeal, not demand itself."""
    __tablename__ = "card_collectible_profiles"

    scryfall_id: Mapped[str] = mapped_column(ForeignKey("tracked_printings.scryfall_id", ondelete="CASCADE"), primary_key=True)
    artist: Mapped[str | None] = mapped_column(String(180))
    illustration_id: Mapped[str | None] = mapped_column(String(36), index=True)
    flavor_name: Mapped[str | None] = mapped_column(String(300))
    border_color: Mapped[str | None] = mapped_column(String(30))
    frame: Mapped[str | None] = mapped_column(String(30))
    promo_types: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    full_art: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    textless: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    story_spotlight: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    variation: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    security_stamp: Mapped[str | None] = mapped_column(String(30))
    watermark: Mapped[str | None] = mapped_column(String(80))
    flavor_text: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class CardCulturalSignal(Base):
    """Timestamped, sourced fandom/collector attention evidence for a card or printing."""
    __tablename__ = "card_cultural_signals"
    __table_args__ = (UniqueConstraint("source", "source_item_id", "target_key", name="uq_card_cultural_source_target"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scryfall_id: Mapped[str | None] = mapped_column(ForeignKey("tracked_printings.scryfall_id", ondelete="CASCADE"), index=True)
    oracle_id: Mapped[str | None] = mapped_column(ForeignKey("card_oracle_profiles.oracle_id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    source_item_id: Mapped[str] = mapped_column(String(180), nullable=False)
    target_key: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    theme_tags: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    headline: Mapped[str] = mapped_column(String(500), nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now, index=True)
    engagement_count: Mapped[int | None] = mapped_column(Integer)
    mention_count: Mapped[int | None] = mapped_column(Integer)
    sentiment: Mapped[float | None] = mapped_column(Numeric(5, 4))
    evidence_confidence: Mapped[float] = mapped_column(Numeric(4, 3), nullable=False, default=0.5)
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class CardSynergyObservation(Base):
    """News-triggered, explainable relationship evidence between two Oracle cards."""
    __tablename__ = "card_synergy_observations"
    __table_args__ = (
        UniqueConstraint(
            "source_oracle_id", "candidate_oracle_id", "source_event_hash",
            name="uq_card_synergy_source_candidate_event",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_oracle_id: Mapped[str] = mapped_column(ForeignKey("card_oracle_profiles.oracle_id", ondelete="CASCADE"), nullable=False, index=True)
    candidate_oracle_id: Mapped[str] = mapped_column(ForeignKey("card_oracle_profiles.oracle_id", ondelete="CASCADE"), nullable=False, index=True)
    source_event_hash: Mapped[str] = mapped_column(ForeignKey("market_news_events.url_hash", ondelete="CASCADE"), nullable=False, index=True)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    source_title: Mapped[str] = mapped_column(String(700), nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    score: Mapped[Decimal] = mapped_column(Numeric(8, 3), nullable=False)
    shared_themes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    complementary_roles: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    methodology_version: Mapped[str] = mapped_column(String(40), nullable=False, default="theme-role-heuristic-v1")
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
