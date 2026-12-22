from datetime import date, datetime, timezone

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
    mana_value: Mapped[float | None] = mapped_column(Numeric(8, 3))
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
