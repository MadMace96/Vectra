"""Evidence coverage reporting without blending unlike signals into a desirability score."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.card_intelligence_models import (
    CardCollectibleProfile,
    CardCulturalSignal,
    CardOracleProfile,
    CardPrintingProfile,
)
from app.competitive_models import CompetitiveDeck, CompetitiveDeckCard, CompetitiveEvent
from app.database import get_db
from app.market_driver_models import CardMarketDriverObservation
from app.models import ExternalPriceObservation, NewsEvent, PriceObservation, TrackedPrinting

router = APIRouter(prefix="/api/v1/market", tags=["market evidence"])


def _latest(values: list[datetime | None]) -> str | None:
    valid = [value for value in values if value is not None]
    if not valid:
        return None
    value = max(valid)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


@router.get("/evidence-coverage/{oracle_id}")
def get_evidence_coverage(oracle_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Show which independent value-driver dimensions MERX has actually measured."""
    profile = db.get(CardOracleProfile, oracle_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Card gameplay profile not found.")

    printings = list(db.scalars(
        select(CardPrintingProfile).where(CardPrintingProfile.oracle_id == oracle_id)
    ).all())
    printing_ids = [row.scryfall_id for row in printings]
    tracked = list(db.scalars(
        select(TrackedPrinting).where(TrackedPrinting.scryfall_id.in_(printing_ids))
    ).all()) if printing_ids else []
    tracked_ids = [row.scryfall_id for row in tracked]

    driver_rows = list(db.scalars(
        select(CardMarketDriverObservation)
        .where(or_(
            CardMarketDriverObservation.oracle_id == oracle_id,
            CardMarketDriverObservation.scryfall_id.in_(printing_ids) if printing_ids else False,
        ))
        .order_by(CardMarketDriverObservation.observed_at.desc())
        .limit(1000)
    ).all())
    cultural_rows = list(db.scalars(
        select(CardCulturalSignal)
        .where(or_(
            CardCulturalSignal.oracle_id == oracle_id,
            CardCulturalSignal.scryfall_id.in_(printing_ids) if printing_ids else False,
        ))
        .order_by(CardCulturalSignal.observed_at.desc())
        .limit(1000)
    ).all())

    price_rows = list(db.scalars(
        select(PriceObservation)
        .where(PriceObservation.scryfall_id.in_(tracked_ids))
        .order_by(PriceObservation.captured_at.desc())
        .limit(5000)
    ).all()) if tracked_ids else []
    collectible_rows = list(db.scalars(
        select(CardCollectibleProfile).where(CardCollectibleProfile.scryfall_id.in_(printing_ids))
    ).all()) if printing_ids else []
    external_price_rows = list(db.scalars(
        select(ExternalPriceObservation)
        .where(ExternalPriceObservation.scryfall_id.in_(tracked_ids))
        .order_by(ExternalPriceObservation.captured_at.desc())
        .limit(5000)
    ).all()) if tracked_ids else []

    # Competitive evidence is matched by exact normalized Oracle card name.
    card_key = profile.name.casefold().strip()
    competitive_rows = list(db.execute(
        select(CompetitiveDeckCard, CompetitiveEvent.started_at)
        .join(CompetitiveDeck, CompetitiveDeck.id == CompetitiveDeckCard.deck_id)
        .join(CompetitiveEvent, CompetitiveEvent.id == CompetitiveDeck.event_id)
        .where(
            func.lower(CompetitiveDeckCard.card_name_key) == card_key,
            CompetitiveDeckCard.board == "mainboard",
            CompetitiveEvent.game == "Magic: The Gathering",
        )
        .order_by(CompetitiveEvent.started_at.desc())
        .limit(5000)
    ).all())

    # NewsEvent stores matched printing references in JSON. Inspect a bounded,
    # recent set and count only exact Scryfall printing IDs.
    catalyst_events = list(db.scalars(
        select(NewsEvent).order_by(NewsEvent.first_seen_at.desc()).limit(500)
    ).all())
    printing_id_set = set(printing_ids)
    matched_catalysts = []
    for event in catalyst_events:
        refs = event.matched_printings if isinstance(event.matched_printings, list) else []
        if any(isinstance(ref, dict) and str(ref.get("scryfall_id") or "") in printing_id_set for ref in refs):
            matched_catalysts.append(event)

    driver_by_dimension: dict[str, list[CardMarketDriverObservation]] = {}
    for row in driver_rows:
        driver_by_dimension.setdefault(row.dimension, []).append(row)

    play_count = len(competitive_rows)
    fandom_count = len(cultural_rows)
    price_count = len(price_rows)
    collector_count = len(collectible_rows)
    catalyst_count = len(matched_catalysts)
    now = datetime.now(timezone.utc)

    dimensions: dict[str, dict[str, Any]] = {
        "play": {
            "status": "observed" if play_count or driver_by_dimension.get("play") else "not_measured",
            "evidence_count": play_count + len(driver_by_dimension.get("play", [])),
            "sources": ["competitive decklists"] if play_count else [],
            "latest_at": _latest([row[1] for row in competitive_rows] + [r.observed_at for r in driver_by_dimension.get("play", [])]),
            "note": "Exact card-name matches in recorded mainboards; deck presence is not proof of format win rate.",
        },
        "collector": {
            "status": "observed" if driver_by_dimension.get("collector") else "metadata_only" if printing_ids or collector_count else "not_measured",
            "evidence_count": len(printings) + collector_count + len(driver_by_dimension.get("collector", [])),
            "sources": (["Scryfall printing metadata"] if printing_ids else []) + (["Scryfall collector attributes"] if collectible_rows else []) + sorted({r.provider for r in driver_by_dimension.get("collector", [])}),
            "latest_at": _latest([r.updated_at for r in printings] + [r.updated_at for r in collectible_rows] + [r.observed_at for r in driver_by_dimension.get("collector", [])]),
            "note": "Printing, rarity, treatment and art metadata describe potential appeal; they do not measure collector demand.",
        },
        "fandom": {
            "status": "observed" if fandom_count or driver_by_dimension.get("fandom") else "not_measured",
            "evidence_count": fandom_count + len(driver_by_dimension.get("fandom", [])),
            "sources": sorted({r.source for r in cultural_rows}),
            "latest_at": _latest([r.observed_at for r in cultural_rows] + [r.observed_at for r in driver_by_dimension.get("fandom", [])]),
            "note": "Source-attributed attention evidence; engagement is not purchase intent or unique buyers.",
        },
        "scarcity": {
            "status": "observed" if driver_by_dimension.get("scarcity") else "metadata_only" if printings else "not_measured",
            "evidence_count": len(printings) + len(driver_by_dimension.get("scarcity", [])),
            "sources": (["Scryfall printing metadata"] if printings else []) + sorted({r.provider for r in driver_by_dimension.get("scarcity", [])}),
            "latest_at": _latest([r.updated_at for r in printings] + [r.observed_at for r in driver_by_dimension.get("scarcity", [])]),
            "note": "Reserved List, rarity, release date and reprint flags are metadata proxies; actual print run and circulating supply are not measured.",
        },
        "availability": {
            "status": "observed" if driver_by_dimension.get("availability") else "not_measured",
            "evidence_count": len(driver_by_dimension.get("availability", [])),
            "sources": sorted({r.provider for r in driver_by_dimension.get("availability", [])}),
            "latest_at": _latest([r.observed_at for r in driver_by_dimension.get("availability", [])]),
            "note": "Only explicitly ingested provider observations are counted; no live listing depth, seller concentration or sales-velocity feed is currently connected.",
        },
        "catalyst": {
            "status": "observed" if catalyst_count or driver_by_dimension.get("catalyst") else "not_measured",
            "evidence_count": catalyst_count + len(driver_by_dimension.get("catalyst", [])),
            "sources": sorted({event.source for event in matched_catalysts}),
            "latest_at": _latest([event.first_seen_at for event in matched_catalysts] + [r.observed_at for r in driver_by_dimension.get("catalyst", [])]),
            "note": "Matched news events are context leads; no causal price effect is assumed.",
        },
        "market_behavior": {
            "status": "observed" if price_count or driver_by_dimension.get("market_behavior") else "not_measured",
            "evidence_count": price_count + len(external_price_rows) + len(driver_by_dimension.get("market_behavior", [])),
            "sources": sorted(({r.provider for r in external_price_rows} | {r.provider for r in price_rows})) if price_count or external_price_rows else [],
            "latest_at": _latest([r.captured_at for r in price_rows] + [r.captured_at for r in external_price_rows] + [r.observed_at for r in driver_by_dimension.get("market_behavior", [])]),
            "note": "Historical price observations measure price behavior, not transaction volume or inventory.",
        },
    }

    measured = sum(1 for item in dimensions.values() if item["status"] in ("observed", "metadata_only"))
    return {
        "oracle_id": oracle_id,
        "card_name": profile.name,
        "generated_at": now.isoformat(),
        "lookback_note": "Source records are bounded to the latest 1,000 driver/cultural observations, 5,000 price observations, and 500 news events where applicable.",
        "printings_known": len(printings),
        "tracked_printings": len(tracked),
        "dimensions_measured_or_metadata_covered": measured,
        "dimensions_total": len(dimensions),
        "coverage_pct": round(measured / len(dimensions) * 100, 1),
        "dimensions": dimensions,
        "interpretation": "Coverage is not a desirability score. not_measured means no connected evidence was found; metadata_only means descriptive attributes exist without a direct demand or supply measurement. Missing evidence is never treated as zero demand.",
    }
