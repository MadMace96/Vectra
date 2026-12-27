import asyncio
from bisect import bisect_left
import html
import hashlib
import math
import os
import re
import secrets
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from statistics import mean, median
from email.utils import parsedate_to_datetime
from typing import Any
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field, HttpUrl, model_validator
from sqlalchemy import and_, case, func, inspect, or_, select, text
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.database import get_db
from app.models import CardbaseImportJob, CardbaseWorkerLease, ExternalPriceObservation, ForecastSnapshot, ForecastSnapshotRun, IngestionRun, NewsEvent, PriceObservation, TrackedPrinting, utc_now
from app.card_intelligence_models import CardCollectibleProfile, CardCulturalSignal, CardOracleProfile, CardPrintingProfile
from app.signals import apply_news_catalysts, backtest_price_series, classify_market_opportunity, evaluate_price_series, select_market_candidates
from app.breakout import backtest_breakout_series, classify_market_segment, measure_price_data_quality, score_adoption_evidence, score_cultural_evidence, select_breakout_candidates, summarize_breakout_backtests
from app.card_intelligence import upsert_scryfall_metadata
from app.strategy import select_trade_watchlists
from app.prediction_engine import adaptive_walk_forward_forecast, shift_empirical_interval
from app.commander_synergy import discover_commander_synergy_candidates

router = APIRouter(prefix="/api/v1/market", tags=["market data"])
SCRYFALL_COLLECTION_URL = "https://api.scryfall.com/cards/collection"
TCGCSV_GROUPS_URL = "https://tcgcsv.com/tcgplayer/1/groups"
SCRYFALL_SEARCH_URL = "https://api.scryfall.com/cards/search"
MARKET_UNIVERSE_QUERIES = (
    # Commander/EDH demand: popular cards with meaningful market value.
    {"q": "game:paper usd>=1", "order": "edhrec", "dir": "desc"},
    # Cross-format demand: keep tournament formats represented independently
    # so Commander popularity cannot crowd out competitive staples.
    {"q": "game:paper legal:standard usd>=0.5", "order": "usd", "dir": "desc"},
    {"q": "game:paper legal:pioneer usd>=1", "order": "usd", "dir": "desc"},
    {"q": "game:paper legal:modern usd>=1", "order": "usd", "dir": "desc"},
    {"q": "game:paper legal:legacy usd>=1", "order": "usd", "dir": "desc"},
    {"q": "game:paper legal:pauper usd>=0.25", "order": "usd", "dir": "desc"},
    # High-end printings where a small percentage move can matter.
    {"q": "game:paper usd>=3", "order": "usd", "dir": "desc"},
    # Recent releases: no price floor, so newly playable cards and cards
    # without a posted market price still enter the catalog for monitoring.
    {"q": "game:paper released:>$RECENT_RELEASE_CUTOFF", "order": "released", "dir": "desc", "pages": 8},
    # Sub-dollar cards: surface inexpensive Commander-relevant breakout seeds.
    {"q": "game:paper usd<1", "order": "edhrec", "dir": "desc", "pages": 5},
)
# Most lanes stay deliberately bounded; recent releases and sub-dollar
# Commander cards receive deeper pagination to reduce discovery blind spots.
MARKET_UNIVERSE_PAGES_PER_QUERY = 4
RECENT_RELEASE_LOOKBACK_DAYS = 365
MARKET_ANALYSIS_WINDOW_SIZE = 2000
MARKET_FORECAST_MODEL_VERSION = "adaptive-walk-forward-news-v1"


class TrackPrinting(BaseModel):
    id: UUID
    name: str = Field(min_length=1, max_length=300)
    set_code: str | None = Field(default=None, max_length=20)
    collector_number: str | None = Field(default=None, max_length=40)


class TrackRequest(BaseModel):
    printings: list[TrackPrinting] = Field(min_length=1, max_length=500)


class CulturalSignalIn(BaseModel):
    scryfall_id: str | None = Field(default=None, max_length=36)
    oracle_id: str | None = Field(default=None, max_length=36)
    source: str = Field(min_length=1, max_length=80)
    source_item_id: str = Field(min_length=1, max_length=180)
    source_url: HttpUrl
    category: str = Field(min_length=1, max_length=50)
    theme_tags: list[str] = Field(default_factory=list, max_length=30)
    headline: str = Field(min_length=1, max_length=500)
    published_at: datetime | None = None
    observed_at: datetime
    engagement_count: int | None = Field(default=None, ge=0)
    mention_count: int | None = Field(default=None, ge=0)
    sentiment: float | None = Field(default=None, ge=-1, le=1)
    evidence_confidence: float = Field(default=0.5, ge=0, le=1)
    metadata_json: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_target_and_timestamps(self):
        if bool(self.scryfall_id) == bool(self.oracle_id):
            raise ValueError("Provide exactly one exact printing ID or Oracle ID.")
        for value in (self.published_at, self.observed_at):
            if value is not None and value.tzinfo is None:
                raise ValueError("Cultural signal timestamps must include a timezone.")
        if not self.source_url.scheme == "https":
            raise ValueError("Cultural signal source URLs must use HTTPS.")
        return self


class CulturalSignalBatchIn(BaseModel):
    observations: list[CulturalSignalIn] = Field(min_length=1, max_length=100)


class EdhrecAdoptionIn(BaseModel):
    card_name: str = Field(min_length=1, max_length=300)
    deck_count: int = Field(ge=0)
    sampled_decks: int = Field(gt=0)
    source_item_id: str = Field(min_length=1, max_length=180)
    source_url: HttpUrl
    observed_at: datetime
    sampled_commander_count: int = Field(default=1, ge=1, le=100)
    sample_cohort_hash: str = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def validate_snapshot(self):
        if self.observed_at.tzinfo is None:
            raise ValueError("EDHREC snapshot timestamps must include a timezone.")
        if self.deck_count > self.sampled_decks:
            raise ValueError("deck_count cannot exceed sampled_decks.")
        if self.source_url.scheme != "https":
            raise ValueError("EDHREC source URLs must use HTTPS.")
        return self


class EdhrecAdoptionBatchIn(BaseModel):
    observations: list[EdhrecAdoptionIn] = Field(min_length=1, max_length=2500)

    @model_validator(mode="after")
    def validate_single_daily_batch(self):
        if len({item.source_item_id for item in self.observations}) != 1:
            raise ValueError("An EDHREC batch must contain one daily source_item_id.")
        if len({item.observed_at for item in self.observations}) != 1:
            raise ValueError("An EDHREC batch must share one observed_at timestamp.")
        if len({item.sampled_decks for item in self.observations}) != 1:
            raise ValueError("An EDHREC batch must share one sampled_decks denominator.")
        if len({item.sampled_commander_count for item in self.observations}) != 1:
            raise ValueError("An EDHREC batch must share one sampled commander count.")
        if len({item.sample_cohort_hash for item in self.observations}) != 1:
            raise ValueError("An EDHREC batch must share one Commander sample cohort.")
        return self


def require_ingestion_token(x_vectra_token: str | None = Header(default=None, alias="X-Vectra-Token")) -> None:
    expected = os.getenv("VECTRA_API_TOKEN")
    if not expected:
        raise HTTPException(status_code=503, detail="Market ingestion is not configured.")
    if not x_vectra_token or not secrets.compare_digest(x_vectra_token, expected):
        raise HTTPException(status_code=401, detail="Invalid API token.")


def decimal_price(value: Any) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        parsed = Decimal(str(value))
        return parsed if parsed.is_finite() and parsed >= 0 else None
    except (InvalidOperation, ValueError):
        return None

def market_analysis_window(total_market_printings: int, as_of: date, page_size: int = MARKET_ANALYSIS_WINDOW_SIZE) -> dict[str, int]:
    """Choose a deterministic rotating slice so large universes are covered over successive days."""
    total = max(0, int(total_market_printings))
    size = max(1, int(page_size))
    window_count = max(1, math.ceil(total / size))
    window_index = (as_of.toordinal() - 1) % window_count
    return {
        "window_size": size,
        "window_count": window_count,
        "window_index": window_index,
        "offset": window_index * size,
        "window_printings": min(size, max(0, total - window_index * size)),
    }


def summarize_market_coverage(total_market_printings: int, analyzed_signals: list[dict[str, Any]], forecasts: list[dict[str, Any]]) -> dict[str, Any]:
    """Expose the actual breadth and price-quality gates behind Market Movers."""
    analyzed = len(analyzed_signals)
    with_price = sum(1 for item in analyzed_signals if item.get("latest_price") is not None)
    fresh = sum(
        1 for item in analyzed_signals
        if item.get("price_observation_age_days") is not None
        and int(item.get("price_observation_age_days") or 0) <= 3
    )
    quality_pass = sum(1 for item in analyzed_signals if float(item.get("price_data_quality_score") or 0) >= 65)
    anomaly_free = sum(1 for item in analyzed_signals if not item.get("price_spike_anomaly"))
    eligible = {
        "7d": 0,
        "30d": 0,
        "90d": 0,
    }
    for item in forecasts:
        if item.get("latest_price") is None:
            continue
        if int(item.get("price_observation_age_days") or 0) > 3:
            continue
        if float(item.get("price_data_quality_score") or 0) < 65 or item.get("price_spike_anomaly"):
            continue
        if item.get("change_7d_pct") is not None and int(item.get("price_observations_7d") or 0) >= 3:
            eligible["7d"] += 1
        if item.get("change_30d_pct") is not None and int(item.get("price_observations_30d") or 0) >= 7:
            eligible["30d"] += 1
        if (item.get("change_90d_pct") is not None
                and int(item.get("price_observations_30d") or 0) >= 15
                and int(item.get("history_days") or 0) >= 80):
            eligible["90d"] += 1
    return {
        "total_active_market_printings": int(total_market_printings),
        "analyzed_printings": analyzed,
        "not_yet_analyzed_printings": max(0, int(total_market_printings) - analyzed),
        "universe_coverage_pct": round(analyzed / total_market_printings * 100, 1) if total_market_printings else 100.0,
        "printings_with_price_history": with_price,
        "printings_with_fresh_price": fresh,
        "printings_passing_quality_floor": quality_pass,
        "printings_without_spike_anomaly": anomaly_free,
        "forecast_ready_printings": len(forecasts),
        "market_mover_eligible_by_period": eligible,
        "analysis_limit": MARKET_ANALYSIS_WINDOW_SIZE,
        "price_observation_granularity": "daily",
        "hourly_refresh_explanation": "Hourly ingestion refreshes the current day's price row; it does not create 24 independent daily observations. Market Movers change when the upstream price value changes or a card crosses an eligibility/ranking threshold.",
    }


def collect_market_mover_snapshot_entries(market_movers: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Index the daily mover shortlist by printing for immutable forward testing."""
    by_printing: dict[str, dict[str, Any]] = {}
    lane_map = (
        ("gainers", "ordinary", "gainers"),
        ("losers", "ordinary", "losers"),
        ("premium_gainers", "premium", "gainers"),
        ("premium_losers", "premium", "losers"),
    )
    for period, lanes in market_movers.items():
        if not isinstance(lanes, dict):
            continue
        try:
            period_days = int(str(period).removesuffix("d"))
        except (TypeError, ValueError):
            continue
        if period_days not in (7, 30, 90):
            continue
        for lane_key, segment, direction in lane_map:
            rows = lanes.get(lane_key) or []
            for rank, item in enumerate(rows, start=1):
                printing_id = str(item.get("printing_id") or "")
                if not printing_id:
                    continue
                entry = {
                    "period_days": period_days,
                    "segment": segment,
                    "direction": direction,
                    "rank": rank,
                    "change_pct": item.get("mover_change_pct"),
                    "change_usd": item.get("mover_change_usd"),
                    "start_price": item.get("mover_start_price"),
                }
                record = by_printing.setdefault(printing_id, {"item": item, "entries": []})
                record["entries"].append(entry)
    return by_printing


def market_mover_follow_through(direction: str, actual_change_pct: float) -> bool:
    """Whether a realized future return continued the mover's original direction."""
    if direction == "gainers":
        return actual_change_pct > 0
    if direction == "losers":
        return actual_change_pct < 0
    return False


async def sync_global_market_universe(db: Session) -> dict[str, Any]:
    """
    Discover a bounded, market-wide candidate universe from Scryfall.
    This is deliberately separate from local collection ownership: rows are
    tagged scope=market unless the printing is already user-tracked.
    """
    discovered: dict[str, dict[str, Any]] = {}
    catalog_only_ids: set[str] = set()
    errors: list[str] = []
    headers = {
        "User-Agent": "MERX-MTG-Market-Universe/0.1",
        "Accept": "application/json",
    }
    async with httpx.AsyncClient(timeout=35, headers=headers) as client:
        recent_cutoff = (utc_now().date() - timedelta(days=RECENT_RELEASE_LOOKBACK_DAYS)).isoformat()
        for query in MARKET_UNIVERSE_QUERIES:
            page_budget = int(query.get("pages", MARKET_UNIVERSE_PAGES_PER_QUERY))
            query_params = {key: value for key, value in query.items() if key != "pages"}
            query_params["q"] = query_params["q"].replace("$RECENT_RELEASE_CUTOFF", recent_cutoff)
            recent_catalog_lane = "$RECENT_RELEASE_CUTOFF" in query["q"]
            for page in range(1, page_budget + 1):
                try:
                    response = await client.get(
                        SCRYFALL_SEARCH_URL,
                        params={**query_params, "unique": "prints", "page": page},
                    )
                    if response.status_code == 404:
                        break
                    response.raise_for_status()
                    payload = response.json()
                    for card in payload.get("data", []):
                        card_id = str(card.get("id") or "")
                        prices = card.get("prices") or {}
                        has_market_price = any(prices.get(key) for key in ("usd", "usd_foil", "usd_etched"))
                        if not card_id or (not has_market_price and not recent_catalog_lane):
                            continue
                        already_discovered = card_id in discovered
                        discovered[card_id] = card
                        if has_market_price:
                            catalog_only_ids.discard(card_id)
                        elif not already_discovered:
                            catalog_only_ids.add(card_id)
                    if not payload.get("has_more"):
                        break
                    await asyncio.sleep(0.12)
                except Exception as exc:
                    errors.append(f"{query['order']} page {page}: {str(exc)[:160]}")
                    break

    now = utc_now()
    added = 0
    refreshed = 0
    catalog_only_added = 0
    # Persist the parent printing rows before inserting intelligence profiles.
    # The API session disables autoflush, and the profile tables have foreign
    # keys to tracked_printings. Without this explicit flush, a bulk discovery
    # can attempt child-profile inserts before newly discovered parent rows.
    for card_id, card in discovered.items():
        row = db.get(TrackedPrinting, card_id)
        if row is None:
            row = TrackedPrinting(
                scryfall_id=card_id,
                name=str(card.get("name") or "Unknown card")[:300],
                set_code=str(card.get("set") or "")[:20] or None,
                collector_number=str(card.get("collector_number") or "")[:40] or None,
                active=card_id not in catalog_only_ids,
                scope="market",
                created_at=now,
                last_seen_at=now,
            )
            db.add(row)
            added += 1
            if card_id in catalog_only_ids:
                catalog_only_added += 1
        else:
            # A printing returned by the global market search is a market candidate
            # even if the user also happens to own it. User ownership is a UI
            # annotation sourced from the collection, not a forecast-universe gate.
            row.scope = "market"
            row.name = str(card.get("name") or row.name)[:300]
            row.set_code = str(card.get("set") or row.set_code or "")[:20] or None
            row.collector_number = str(card.get("collector_number") or row.collector_number or "")[:40] or None
            # Never deactivate an already-priced printing just because a
            # recent-catalog result currently has no price for it.
            row.active = row.active or card_id not in catalog_only_ids
            row.last_seen_at = now
            refreshed += 1

    if discovered:
        db.flush()

    gameplay_profiles_updated = 0
    for card in discovered.values():
        if upsert_scryfall_metadata(db, card):
            gameplay_profiles_updated += 1

    if discovered:
        db.commit()
    return {
        "status": "partial" if errors else "completed",
        "queries": len(MARKET_UNIVERSE_QUERIES),
        "pages_per_query_default": MARKET_UNIVERSE_PAGES_PER_QUERY,
        "pages_requested": sum(int(query.get("pages", MARKET_UNIVERSE_PAGES_PER_QUERY)) for query in MARKET_UNIVERSE_QUERIES),
        "recent_release_lookback_days": RECENT_RELEASE_LOOKBACK_DAYS,
        "discovered_printings": len(discovered),
        "priced_discovered_printings": len(discovered) - len(catalog_only_ids),
        "recent_catalog_only_printings": len(catalog_only_ids),
        "new_market_printings": added - catalog_only_added,
        "new_catalog_only_printings": catalog_only_added,
        "refreshed_printings": refreshed,
        "gameplay_profiles_updated": gameplay_profiles_updated,
        "errors": errors,
        "coverage_note": "Broad but bounded Scryfall discovery with a rolling 365-day recent-release lane that has no USD price floor, a deeper sub-$1 Commander lane, and separate priced versus catalog-only counts. This is a growing candidate universe, not an exhaustive catalog of every paper printing.",
    }


def load_price_history_by_printing(
    db: Session,
    printing_ids: list[str],
    cutoff: date,
) -> dict[str, list[PriceObservation]]:
    """Load Scryfall snapshots plus preferred MTGJSON/Cardbase TCGplayer USD history in two batched queries."""
    if not printing_ids:
        return {}
    rows = db.scalars(
        select(PriceObservation)
        .where(
            PriceObservation.scryfall_id.in_(printing_ids),
            PriceObservation.observed_on >= cutoff,
        )
        .order_by(PriceObservation.scryfall_id.asc(), PriceObservation.observed_on.asc())
    ).all()
    grouped: dict[str, list[PriceObservation]] = {}
    by_date: dict[str, dict[date, PriceObservation]] = {}
    for row in rows:
        grouped.setdefault(row.scryfall_id, []).append(row)
        by_date.setdefault(row.scryfall_id, {})[row.observed_on] = row

    # Only use TCGplayer retail series denominated in USD. Cardmarket EUR and
    # dealer buylist series remain available in the raw archive but are not
    # mixed into the USD market-price forecast.
    external_rows = db.scalars(
        select(ExternalPriceObservation)
        .where(
            ExternalPriceObservation.scryfall_id.in_(printing_ids),
            ExternalPriceObservation.observed_on >= cutoff,
            ExternalPriceObservation.vendor == "tcgplayer",
            # Match the supported finish vocabulary used below. This lets
            # PostgreSQL constrain the finish component of the existing
            # (scryfall_id, vendor, finish, price_type, currency, observed_on)
            # unique index instead of loading unrelated Cardbase finish rows.
            ExternalPriceObservation.finish.in_(("normal", "nonfoil", "non-foil", "foil", "etched")),
            ExternalPriceObservation.price_type == "retail",
            ExternalPriceObservation.currency == "USD",
        )
        .order_by(ExternalPriceObservation.scryfall_id.asc(), ExternalPriceObservation.observed_on.asc())
    ).all()

    # Historical archive reads are strictly opt-in. PostgreSQL remains the
    # source of truth for live rows; archived rows only fill missing keys.
    from app.historical_archive import archive_store_from_env

    archive = archive_store_from_env()
    if archive is not None:
        db_keys = {
            (row.scryfall_id, row.vendor, row.finish, row.price_type, row.currency, row.observed_on)
            for row in external_rows
        }
        archived_rows = archive.read_observations(printing_ids, cutoff, date.today())
        external_rows.extend(
            row for row in archived_rows
            if row.vendor.strip().lower() == "tcgplayer"
            and row.price_type.strip().lower() == "retail"
            and row.currency.strip().upper() == "USD"
            and (row.scryfall_id, row.vendor, row.finish, row.price_type, row.currency, row.observed_on) not in db_keys
        )

    # Prefer MTGJSON's current 90-day TCGplayer series for a printing. Do not
    # splice its dollar-denominated series together with older Cardbase raw
    # values, whose unit scale is intentionally not assumed.
    mtgjson_printings = {row.scryfall_id for row in external_rows if row.provider == "mtgjson"}
    if mtgjson_printings:
        external_rows = [
            row for row in external_rows
            if row.provider == "mtgjson" or row.scryfall_id not in mtgjson_printings
        ]

    finish_fields = {
        "normal": "market_usd",
        "nonfoil": "market_usd",
        "non-foil": "market_usd",
        "foil": "foil_usd",
        "etched": "etched_usd",
    }
    for external in external_rows:
        field = finish_fields.get(external.finish.strip().lower())
        if field is None:
            continue
        printing_dates = by_date.setdefault(external.scryfall_id, {})
        point = printing_dates.get(external.observed_on)
        if point is None:
            point = PriceObservation(
                scryfall_id=external.scryfall_id,
                observed_on=external.observed_on,
                captured_at=datetime.combine(external.observed_on, datetime.min.time(), tzinfo=timezone.utc),
                provider="cardbase",
                price_source="tcgplayer_retail_historical",
            )
            printing_dates[external.observed_on] = point
            grouped.setdefault(external.scryfall_id, []).append(point)
        # Keep a same-day Scryfall snapshot authoritative; Cardbase fills dates
        # and finishes that the current snapshot table does not already cover.
        existing_value = getattr(point, field, None)
        try:
            existing_price = float(existing_value)
            existing_usable = math.isfinite(existing_price) and existing_price > 0
        except (TypeError, ValueError, OverflowError):
            existing_usable = False
        try:
            cardbase_price = float(external.raw_price)
            cardbase_usable = math.isfinite(cardbase_price) and cardbase_price > 0
        except (TypeError, ValueError, OverflowError):
            cardbase_usable = False

        # A zero or non-finite Scryfall value is not a usable market price.
        # Let a positive Cardbase observation fill that hole just as it fills
        # a NULL finish, while preserving any valid Scryfall price.
        if not existing_usable and cardbase_usable:
            setattr(point, field, external.raw_price)
            # Track the capture time for the selected finish separately from
            # other finishes on the same calendar date.
            setattr(point, f"_{field}_captured_at", external.captured_at)
            if point.provider != "cardbase":
                point.provider = "scryfall+cardbase"
                point.price_source = "tcgplayer_reported+cardbase_retail"

    for printing_id, history in grouped.items():
        history.sort(key=lambda point: point.observed_on)
    return grouped


def build_canonical_market_series(history: list[PriceObservation]) -> dict[str, Any]:
    """Build one finish-consistent USD price series for signals and backtests.

    Prefer the regular/nonfoil market series when it exists anywhere in the
    history. Fall back to foil, then etched, only when the preferred finish has
    no usable observations at all. Never switch finishes to fill individual
    daily gaps: that can create artificial price jumps.
    """
    finish_fields = (
        ("normal", "market_usd"),
        ("foil", "foil_usd"),
        ("etched", "etched_usd"),
    )
    def usable(value: Any) -> bool:
        try:
            price = float(value)
        except (TypeError, ValueError, OverflowError):
            return False
        return math.isfinite(price) and price > 0

    selected_finish = None
    selected_field = None
    for finish, field in finish_fields:
        if any(usable(getattr(row, field, None)) for row in history):
            selected_finish, selected_field = finish, field
            break

    if selected_field is None:
        return {"finish": None, "points": [], "input_watermark": None}

    points = []
    watermarks = []
    for row in sorted(history, key=lambda item: item.observed_on):
        value = getattr(row, selected_field, None)
        if not usable(value):
            continue
        price = float(value)
        points.append({"date": row.observed_on, "price": price})
        captured_at = (
            getattr(row, f"_{selected_field}_captured_at", None)
            or getattr(row, "captured_at", None)
        )
        if captured_at is not None:
            watermarks.append(captured_at)

    watermark = max(watermarks) if watermarks else None
    return {
        "finish": selected_finish,
        "points": points,
        "input_watermark": watermark.isoformat() if watermark is not None else None,
    }


def _market_price_history_coverage(db: Session, total: int, today: date | None = None) -> dict[str, Any]:
    """Measure recent Cardbase coverage using the same one-finish-at-a-time rule as forecasts."""
    current_day = today or datetime.now(timezone.utc).date()
    windows = (30, 90, 180)
    expressions = []
    for days in windows:
        cutoff = current_day - timedelta(days=days - 1)
        expressions.extend((
            func.count(func.distinct(ExternalPriceObservation.observed_on)).filter(ExternalPriceObservation.observed_on >= cutoff).label(f"points_{days}d"),
            func.min(ExternalPriceObservation.observed_on).filter(ExternalPriceObservation.observed_on >= cutoff).label(f"first_{days}d"),
            func.max(ExternalPriceObservation.observed_on).filter(ExternalPriceObservation.observed_on >= cutoff).label(f"last_{days}d"),
        ))
    normalized_finish = case(
        (ExternalPriceObservation.finish.in_(("normal", "nonfoil", "non-foil")), "normal"),
        (ExternalPriceObservation.finish == "foil", "foil"),
        (ExternalPriceObservation.finish == "etched", "etched"),
        else_="other",
    )
    mtgjson_printings = select(ExternalPriceObservation.scryfall_id).where(
        ExternalPriceObservation.vendor == "tcgplayer",
        ExternalPriceObservation.price_type == "retail",
        ExternalPriceObservation.currency == "USD",
        ExternalPriceObservation.provider == "mtgjson",
    )
    rows = db.execute(
        select(
            ExternalPriceObservation.scryfall_id,
            normalized_finish.label("finish"),
            *expressions,
        )
        .select_from(ExternalPriceObservation)
        .join(TrackedPrinting, TrackedPrinting.scryfall_id == ExternalPriceObservation.scryfall_id)
        .where(
            TrackedPrinting.active.is_(True),
            ExternalPriceObservation.vendor == "tcgplayer",
            ExternalPriceObservation.price_type == "retail",
            ExternalPriceObservation.currency == "USD",
            ExternalPriceObservation.finish.in_(("normal", "nonfoil", "non-foil", "foil", "etched")),
            ExternalPriceObservation.observed_on >= current_day - timedelta(days=179),
            or_(
                ExternalPriceObservation.provider == "mtgjson",
                ~ExternalPriceObservation.scryfall_id.in_(mtgjson_printings),
            ),
        )
        .group_by(ExternalPriceObservation.scryfall_id, normalized_finish)
    ).all()

    finish_priority = {"normal": 0, "nonfoil": 0, "non-foil": 0, "foil": 1, "etched": 2}
    by_printing: dict[str, list[Any]] = {}
    for row in rows:
        by_printing.setdefault(row.scryfall_id, []).append(row)

    result: dict[str, Any] = {}
    for index, days in enumerate(windows):
        point_total = 0
        with_history = 0
        forecast_ready = 0
        first_index = 3 + index * 3
        last_index = first_index + 1
        count_index = first_index - 1
        for finish_rows in by_printing.values():
            candidates = sorted(
                (row for row in finish_rows if int(row[count_index] or 0) > 0),
                key=lambda row: finish_priority.get(str(row.finish).strip().lower(), 99),
            )
            if not candidates:
                continue
            chosen = candidates[0]
            points = int(chosen[count_index] or 0)
            first_day, last_day = chosen[first_index], chosen[last_index]
            point_total += points
            with_history += 1
            if points >= 7 and first_day is not None and last_day is not None and (last_day - first_day).days >= 6:
                forecast_ready += 1
        result[f"{days}d"] = {
            "eligible_price_points": point_total,
            "printings_with_history": with_history,
            "printings_without_history": max(0, total - with_history),
            "coverage_percent": round(with_history / total * 100, 1) if total else 100.0,
            "printings_meeting_forecast_minimum": forecast_ready,
            "forecast_minimum": "7 observations across at least 7 calendar days, on one finish",
        }
    return result


def _record_market_ingestion_failure(db: Session, run_id: int, error: Exception) -> None:
    db.rollback()
    failed_run = db.get(IngestionRun, run_id)
    if failed_run is not None:
        failed_run.status = "failed"
        failed_run.finished_at = utc_now()
        failed_run.error_message = str(error)[:1000]
        db.commit()


def _interrupt_stale_market_ingestions(db: Session, now: datetime, stale_minutes: int = 30) -> int:
    # Universe discovery should finish quickly; a populated full price refresh
    # is allowed substantially longer before it can be considered abandoned.
    empty_run_cutoff = now - timedelta(minutes=stale_minutes)
    long_run_cutoff = now - timedelta(hours=6)
    stale_runs = list(db.scalars(
        select(IngestionRun).where(
            IngestionRun.status == "running",
            or_(
                and_(IngestionRun.tracked_count == 0, IngestionRun.started_at < empty_run_cutoff),
                IngestionRun.started_at < long_run_cutoff,
            ),
        )
    ).all())
    for stale in stale_runs:
        stale.status = "interrupted"
        stale.finished_at = now
        stale.error_message = (
            "Recovered as interrupted after exceeding the ingestion stale threshold "
            "(30 minutes before tracking is populated; 6 hours after). A later scheduled run may safely restart."
        )
    if stale_runs:
        db.commit()
    return len(stale_runs)


@router.get("/status", dependencies=[Depends(require_ingestion_token)])
def market_status(db: Session = Depends(get_db)) -> dict[str, Any]:
    tracked = int(db.scalar(select(func.count()).select_from(TrackedPrinting).where(TrackedPrinting.active.is_(True))) or 0)
    user_tracked = int(db.scalar(select(func.count()).select_from(TrackedPrinting).where(TrackedPrinting.active.is_(True), TrackedPrinting.scope == "user")) or 0)
    market_universe = int(db.scalar(select(func.count()).select_from(TrackedPrinting).where(TrackedPrinting.active.is_(True), TrackedPrinting.scope == "market")) or 0)
    observations = int(db.scalar(select(func.count()).select_from(PriceObservation)) or 0)
    cardbase_observations = int(db.scalar(select(func.count()).select_from(ExternalPriceObservation)) or 0)
    cardbase_printings = int(db.scalar(select(func.count(func.distinct(ExternalPriceObservation.scryfall_id))).select_from(ExternalPriceObservation)) or 0)
    with_history = int(db.scalar(select(func.count(func.distinct(PriceObservation.scryfall_id))).select_from(PriceObservation)) or 0)
    latest_run = db.scalar(select(IngestionRun).order_by(IngestionRun.started_at.desc()).limit(1))
    latest_cardbase_job = db.scalar(select(CardbaseImportJob).order_by(CardbaseImportJob.id.desc()).limit(1))
    cardbase_lease = db.get(CardbaseWorkerLease, "cardbase-import")
    latest_snapshot_run = db.scalar(select(ForecastSnapshotRun).order_by(ForecastSnapshotRun.snapshot_date.desc()).limit(1))
    snapshot_rows = int(db.scalar(select(func.count()).select_from(ForecastSnapshot)) or 0)
    research_events = int(db.scalar(select(func.count()).select_from(NewsEvent)) or 0)
    latest_research_seen_at = db.scalar(select(func.max(NewsEvent.first_seen_at)))
    cultural_observations = int(db.scalar(select(func.count()).select_from(CardCulturalSignal)) or 0)
    edhrec_observations = int(db.scalar(
        select(func.count()).select_from(CardCulturalSignal).where(CardCulturalSignal.source == "EDHREC")
    ) or 0)
    latest_edhrec_observed_at = db.scalar(
        select(func.max(CardCulturalSignal.observed_at)).where(CardCulturalSignal.source == "EDHREC")
    )
    oracle_profiles = int(db.scalar(select(func.count()).select_from(CardOracleProfile)) or 0)
    fresh_oracle_profiles = int(db.scalar(
        select(func.count()).select_from(CardOracleProfile)
        .where(CardOracleProfile.supply_checked_at >= utc_now() - timedelta(days=30))
    ) or 0)
    eligible_external = (
        ExternalPriceObservation.vendor == "tcgplayer",
        ExternalPriceObservation.price_type == "retail",
        ExternalPriceObservation.currency == "USD",
        ExternalPriceObservation.finish.in_(("normal", "nonfoil", "non-foil", "foil", "etched")),
    )
    latest_external_observed_on = db.scalar(
        select(func.max(ExternalPriceObservation.observed_on)).where(*eligible_external)
    )
    latest_external_captured_at = db.scalar(
        select(func.max(ExternalPriceObservation.captured_at)).where(*eligible_external)
    )
    schema_revision = None
    if inspect(db.get_bind()).has_table("alembic_version"):
        schema_revision = db.scalar(text("SELECT version_num FROM alembic_version"))
    history_coverage = _market_price_history_coverage(db, tracked)
    now = utc_now()
    ingestion_age_seconds = max(0, int((now - latest_run.started_at).total_seconds())) if latest_run else None
    lease_expires_at = cardbase_lease.expires_at if cardbase_lease is not None else None
    if lease_expires_at is not None and lease_expires_at.tzinfo is None:
        lease_expires_at = lease_expires_at.replace(tzinfo=timezone.utc)
    lease_active = bool(
        cardbase_lease is not None
        and cardbase_lease.owner_token
        and lease_expires_at is not None
        and lease_expires_at > now
    )
    return {
        "tracked_printings": tracked,
        "user_tracked_printings": user_tracked,
        "market_universe_printings": market_universe,
        "printings_with_history": with_history,
        "price_observations": observations,
        "cardbase_historical_price_points": cardbase_observations,
        "cardbase_printings_with_history": cardbase_printings,
        "cardbase_history_coverage": history_coverage,
        "latest_ingestion": {
            "status": latest_run.status,
            "started_at": latest_run.started_at.isoformat(),
            "finished_at": latest_run.finished_at.isoformat() if latest_run.finished_at else None,
            "age_seconds": ingestion_age_seconds,
            "stale": bool(latest_run.status == "running" and ingestion_age_seconds is not None and ((latest_run.tracked_count == 0 and ingestion_age_seconds > 1800) or ingestion_age_seconds > 21600)),
            "tracked": latest_run.tracked_count,
            "updated": latest_run.updated_count,
            "missing_prices": latest_run.missing_price_count,
            "error": latest_run.error_message,
        } if latest_run else None,
        "pipeline": {
            "database_schema_revision": schema_revision,
            "cardbase": {
                "latest_job": {
                    "id": latest_cardbase_job.id,
                    "status": latest_cardbase_job.status,
                    "started_at": latest_cardbase_job.started_at.isoformat() if latest_cardbase_job.started_at else None,
                    "finished_at": latest_cardbase_job.finished_at.isoformat() if latest_cardbase_job.finished_at else None,
                    "attempted_printings": latest_cardbase_job.attempted_printings,
                    "failed_printings": latest_cardbase_job.failed_printings,
                    "imported_points": latest_cardbase_job.imported_points,
                    "scope_printings": len(latest_cardbase_job.scope_ids or []),
                    "error": latest_cardbase_job.error_message,
                } if latest_cardbase_job else None,
                "worker_lease": {
                    "active": lease_active,
                    "job_id": cardbase_lease.job_id,
                    "expires_at": cardbase_lease.expires_at.isoformat() if cardbase_lease.expires_at else None,
                } if cardbase_lease else {"active": False, "job_id": None, "expires_at": None},
            },
            "research": {
                "archived_events": research_events,
                "latest_first_seen_at": latest_research_seen_at.isoformat() if latest_research_seen_at else None,
            },
            "supply": {
                "oracle_profiles": oracle_profiles,
                "fresh_oracle_profiles": fresh_oracle_profiles,
                "freshness_window_days": 30,
            },
            "cultural_demand": {
                "observations": cultural_observations,
                "edhrec_snapshots": edhrec_observations,
                "latest_edhrec_observed_at": latest_edhrec_observed_at.isoformat() if latest_edhrec_observed_at else None,
                "edhrec_source_note": "Unofficial EDHREC frontend JSON; sampled top Commander lists only.",
            },
            "historical_prices": {
                "latest_tcgplayer_usd_retail_observed_on": latest_external_observed_on.isoformat() if latest_external_observed_on else None,
                "latest_tcgplayer_usd_retail_captured_at": latest_external_captured_at.isoformat() if latest_external_captured_at else None,
            },
            "forecast_snapshots": {
                "latest_run": {
                    "snapshot_date": latest_snapshot_run.snapshot_date.isoformat(),
                    "model_version": latest_snapshot_run.model_version,
                    "horizon_days": latest_snapshot_run.horizon_days,
                    "status": latest_snapshot_run.status,
                    "tracked": latest_snapshot_run.tracked_count,
                    "forecast_ready": latest_snapshot_run.forecast_ready_count,
                    "snapshots_saved": latest_snapshot_run.snapshot_count,
                    "source_watermark": latest_snapshot_run.source_watermark.isoformat() if latest_snapshot_run.source_watermark else None,
                } if latest_snapshot_run else None,
                "total_snapshot_rows": snapshot_rows,
            },
        },
    }


@router.post("/cultural-signals/ingest", dependencies=[Depends(require_ingestion_token)])
def ingest_cultural_signals(
    payload: CulturalSignalBatchIn,
    db: Session = Depends(get_db),
) -> dict[str, int]:
    """Idempotently ingest sourced attention/adoption observations; never infer price direction here."""
    inserted = updated = skipped = 0
    for item in payload.observations:
        if item.scryfall_id:
            if db.get(TrackedPrinting, item.scryfall_id) is None:
                skipped += 1
                continue
            target_key = "printing:" + item.scryfall_id
        else:
            if db.get(CardOracleProfile, item.oracle_id) is None:
                skipped += 1
                continue
            target_key = "oracle:" + str(item.oracle_id)

        row = db.scalar(select(CardCulturalSignal).where(
            CardCulturalSignal.source == item.source.strip(),
            CardCulturalSignal.source_item_id == item.source_item_id.strip(),
            CardCulturalSignal.target_key == target_key,
        ))
        values = {
            "scryfall_id": item.scryfall_id,
            "oracle_id": item.oracle_id,
            "source": item.source.strip(),
            "source_item_id": item.source_item_id.strip(),
            "target_key": target_key,
            "source_url": str(item.source_url),
            "category": item.category.strip().lower(),
            "theme_tags": list(dict.fromkeys(tag.strip().lower() for tag in item.theme_tags if tag.strip()))[:30],
            "headline": item.headline.strip(),
            "published_at": item.published_at,
            "observed_at": item.observed_at,
            "engagement_count": item.engagement_count,
            "mention_count": item.mention_count,
            "sentiment": item.sentiment,
            "evidence_confidence": item.evidence_confidence,
            "metadata_json": item.metadata_json,
        }
        if row is None:
            db.add(CardCulturalSignal(**values))
            inserted += 1
        else:
            for key, value in values.items():
                setattr(row, key, value)
            updated += 1
    db.commit()
    return {
        "received": len(payload.observations),
        "inserted": inserted,
        "updated": updated,
        "skipped_unknown_card": skipped,
    }


@router.post("/cultural-signals/ingest-edhrec", dependencies=[Depends(require_ingestion_token)])
def ingest_edhrec_adoption(
    payload: EdhrecAdoptionBatchIn,
    db: Session = Depends(get_db),
) -> dict[str, int]:
    """Persist a complete daily EDHREC top-list sample against unambiguous Oracle profiles."""
    source_item_id = payload.observations[0].source_item_id
    observed_at = payload.observations[0].observed_at
    sampled_decks = payload.observations[0].sampled_decks
    sampled_commanders = payload.observations[0].sampled_commander_count
    sample_cohort_hash = payload.observations[0].sample_cohort_hash
    source_url = str(payload.observations[0].source_url)
    names = {item.card_name.strip().lower() for item in payload.observations}
    known_oracle_ids = set(db.scalars(
        select(CardCulturalSignal.oracle_id).where(
            CardCulturalSignal.source == "EDHREC",
            CardCulturalSignal.oracle_id.is_not(None),
        ).distinct()
    ).all())
    profiles = list(db.scalars(select(CardOracleProfile).where(
        or_(
            func.lower(CardOracleProfile.name).in_(names),
            CardOracleProfile.oracle_id.in_(known_oracle_ids) if known_oracle_ids else False,
        )
    )).all())
    profiles_by_name: dict[str, list[CardOracleProfile]] = {}
    profiles_by_id = {profile.oracle_id: profile for profile in profiles}
    for profile in profiles:
        profiles_by_name.setdefault(profile.name.casefold(), []).append(profile)

    existing_rows = list(db.scalars(select(CardCulturalSignal).where(
        CardCulturalSignal.source == "EDHREC",
        CardCulturalSignal.source_item_id == source_item_id,
    )).all())
    existing_by_target = {row.target_key: row for row in existing_rows}
    seen_oracle_ids: set[str] = set()
    ambiguous_oracle_ids: set[str] = set()
    inserted = updated = skipped_unknown = skipped_ambiguous = 0

    def persist_snapshot(oracle: CardOracleProfile, deck_count: int, headline: str) -> None:
        nonlocal inserted, updated
        target_key = "oracle:" + oracle.oracle_id
        metadata = {
            "metric_type": "cumulative_deck_adoption",
            "deck_count": deck_count,
            "sampled_decks": sampled_decks,
            "sampled_commander_count": sampled_commanders,
            "sample_cohort_hash": sample_cohort_hash,
            "coverage": "sampled_top_lists_lower_bound",
            "methodology": "sum of EDHREC card inclusion counts across sampled commander pages; missing cards in top lists are treated as zero; cumulative snapshot, not new deck additions",
        }
        values = {
            "scryfall_id": None,
            "oracle_id": oracle.oracle_id,
            "source": "EDHREC",
            "source_item_id": source_item_id,
            "target_key": target_key,
            "source_url": source_url,
            "category": "commander_adoption",
            "theme_tags": [],
            "headline": headline,
            "published_at": observed_at,
            "observed_at": observed_at,
            "engagement_count": None,
            "mention_count": None,
            "sentiment": None,
            "evidence_confidence": 0.7,
            "metadata_json": metadata,
        }
        row = existing_by_target.get(target_key)
        if row is None:
            row = CardCulturalSignal(**values)
            db.add(row)
            existing_by_target[target_key] = row
            inserted += 1
        else:
            for key, value in values.items():
                setattr(row, key, value)
            updated += 1

    for item in payload.observations:
        matches = profiles_by_name.get(item.card_name.strip().casefold(), [])
        if not matches:
            skipped_unknown += 1
            continue
        if len(matches) != 1:
            ambiguous_oracle_ids.update(profile.oracle_id for profile in matches)
            skipped_ambiguous += 1
            continue
        oracle = matches[0]
        seen_oracle_ids.add(oracle.oracle_id)
        persist_snapshot(oracle, item.deck_count, "EDHREC sampled Commander inclusion for " + oracle.name)

    # A complete daily sample also records zero top-list inclusion for cards
    # observed on earlier runs but absent from today's sampled top lists. This
    # prevents stale positive counts from looking current forever.
    zero_filled = 0
    for oracle_id in known_oracle_ids - seen_oracle_ids - ambiguous_oracle_ids:
        oracle = profiles_by_id.get(oracle_id)
        if oracle is None:
            continue
        persist_snapshot(oracle, 0, "No inclusion in today's sampled EDHREC top lists: " + oracle.name)
        zero_filled += 1

    db.commit()
    return {
        "received": len(payload.observations),
        "inserted": inserted,
        "updated": updated,
        "zero_filled_previous_cards": zero_filled,
        "skipped_unknown_card": skipped_unknown,
        "skipped_ambiguous_card": skipped_ambiguous,
    }


@router.post("/track", dependencies=[Depends(require_ingestion_token)])
def track_printings(payload: TrackRequest, db: Session = Depends(get_db)) -> dict[str, int]:
    now = utc_now()
    added = 0
    for item in payload.printings:
        key = str(item.id)
        row = db.get(TrackedPrinting, key)
        if row is None:
            row = TrackedPrinting(scryfall_id=key, name=item.name, set_code=item.set_code, collector_number=item.collector_number, active=True, created_at=now, last_seen_at=now)
            db.add(row)
            added += 1
        else:
            row.name = item.name
            row.set_code = item.set_code
            row.collector_number = item.collector_number
            row.active = True
            row.scope = "user"
            row.last_seen_at = now
    db.commit()
    return {"received": len(payload.printings), "newly_tracked": added}


@router.post("/ingest/daily", dependencies=[Depends(require_ingestion_token)])
async def ingest_daily_prices(db: Session = Depends(get_db)) -> dict[str, Any]:
    started = utc_now()
    _interrupt_stale_market_ingestions(db, started)
    run = IngestionRun(started_at=started, status="running")
    db.add(run)
    db.commit()
    db.refresh(run)

    try:
        universe_sync = await sync_global_market_universe(db)
    except Exception as exc:
        # A failed flush/commit leaves SQLAlchemy's transaction unusable until
        # rollback. Reload the durable run row before recording the failure.
        _record_market_ingestion_failure(db, run.id, exc)
        raise
    tracked = list(db.scalars(select(TrackedPrinting).where(TrackedPrinting.active.is_(True))).all())
    run.tracked_count = len(tracked)
    db.commit()
    if not tracked:
        run.status = "completed"
        run.finished_at = utc_now()
        db.commit()
        return {"status": "completed", "tracked": 0, "updated": 0, "missing_prices": 0, "market_universe": universe_sync}

    updated = 0
    missing = 0
    gameplay_profiles_updated = 0
    fallback_candidates: list[tuple[TrackedPrinting, dict[str, Any], PriceObservation]] = []
    fallback_handled: set[str] = set()
    today = datetime.now(timezone.utc).date()
    try:
        headers = {
            "User-Agent": "Vectra-MTG/0.2 (market history collector)",
            "Accept": "application/json;q=0.9,*/*;q=0.8",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=45, headers=headers) as client:
            for offset in range(0, len(tracked), 75):
                batch = tracked[offset:offset + 75]
                response = await client.post(SCRYFALL_COLLECTION_URL, json={"identifiers": [{"id": row.scryfall_id} for row in batch]})
                response.raise_for_status()
                payload = response.json()
                returned = payload.get("data", [])
                by_id = {str(card.get("id")): card for card in returned if card.get("id")}
                for tracked_row in batch:
                    card = by_id.get(tracked_row.scryfall_id)
                    if not card:
                        missing += 1
                        continue
                    if upsert_scryfall_metadata(db, card):
                        gameplay_profiles_updated += 1
                    prices = card.get("prices") or {}
                    market = decimal_price(prices.get("usd"))
                    foil = decimal_price(prices.get("usd_foil"))
                    etched = decimal_price(prices.get("usd_etched"))
                    observation = db.scalar(select(PriceObservation).where(
                        PriceObservation.scryfall_id == tracked_row.scryfall_id,
                        PriceObservation.observed_on == today,
                    ))
                    if observation is None:
                        observation = PriceObservation(scryfall_id=tracked_row.scryfall_id, observed_on=today)
                        db.add(observation)
                    observation.captured_at = utc_now()
                    observation.market_usd = market
                    observation.foil_usd = foil
                    observation.etched_usd = etched
                    observation.tcgplayer_product_id = card.get("tcgplayer_id")
                    observation.provider = "scryfall"
                    observation.price_source = "tcgplayer_reported"
                    if market is not None or foil is not None or etched is not None:
                        updated += 1
                    elif card.get("tcgplayer_id") is not None and tracked_row.set_code:
                        fallback_candidates.append((tracked_row, card, observation))
                    else:
                        missing += 1
                db.commit()
                if offset + 75 < len(tracked):
                    await asyncio.sleep(0.12)

            # TCGCSV mirrors TCGplayer's own Market Price field and provides a
            # daily fallback when Scryfall has no price for an exact printing.
            if fallback_candidates:
                try:
                    groups_response = await client.get(TCGCSV_GROUPS_URL)
                    groups_response.raise_for_status()
                    groups = groups_response.json().get("results", [])
                    groups_by_code = {
                        str(group.get("abbreviation", "")).strip().lower(): int(group["groupId"])
                        for group in groups if group.get("abbreviation") and group.get("groupId")
                    }
                    by_group: dict[int, list[tuple[TrackedPrinting, dict[str, Any], PriceObservation]]] = {}
                    for candidate in fallback_candidates:
                        tracked_row, card, observation = candidate
                        group_id = groups_by_code.get(str(tracked_row.set_code or "").strip().lower())
                        if group_id:
                            by_group.setdefault(group_id, []).append(candidate)
                    for group_id, candidates in by_group.items():
                        await asyncio.sleep(0.12)
                        price_response = await client.get(f"https://tcgcsv.com/tcgplayer/1/{group_id}/prices")
                        price_response.raise_for_status()
                        price_rows = price_response.json().get("results", [])
                        prices_by_product: dict[int, list[dict[str, Any]]] = {}
                        for price_row in price_rows:
                            product_id = price_row.get("productId")
                            if product_id is not None:
                                prices_by_product.setdefault(int(product_id), []).append(price_row)
                        for tracked_row, card, observation in candidates:
                            records = prices_by_product.get(int(card["tcgplayer_id"]), [])
                            filled = False
                            for record in records:
                                market_price = decimal_price(record.get("marketPrice"))
                                if market_price is None:
                                    continue
                                subtype = str(record.get("subTypeName") or "").lower()
                                field = "etched_usd" if "etched" in subtype else "foil_usd" if "foil" in subtype else "market_usd"
                                if getattr(observation, field) is None:
                                    setattr(observation, field, market_price)
                                    filled = True
                            if filled:
                                observation.provider = "tcgcsv"
                                observation.price_source = "tcgplayer_market_price"
                                updated += 1
                            else:
                                missing += 1
                            fallback_handled.add(tracked_row.scryfall_id)
                    missing += sum(1 for row, _, _ in fallback_candidates if row.scryfall_id not in fallback_handled)
                except Exception:
                    missing += sum(1 for row, _, _ in fallback_candidates if row.scryfall_id not in fallback_handled)
                db.commit()

        run.status = "completed"
        run.updated_count = updated
        run.missing_price_count = missing
        run.finished_at = utc_now()
        db.commit()
        return {"status": "completed", "tracked": len(tracked), "updated": updated, "missing_prices": missing, "observed_on": today.isoformat(), "gameplay_profiles_updated": gameplay_profiles_updated, "market_universe": universe_sync}
    except Exception as exc:
        db.rollback()
        run = db.get(IngestionRun, run.id)
        if run:
            run.status = "failed"
            run.updated_count = updated
            run.missing_price_count = missing
            run.error_message = str(exc)[:1000]
            run.finished_at = utc_now()
            db.commit()
        raise HTTPException(status_code=502, detail="Daily price ingestion failed: " + str(exc)[:300]) from exc


@router.get("/prices/{scryfall_id}")
def get_price_history(
    scryfall_id: UUID,
    days: int = Query(default=365, ge=1, le=1825),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    key = str(scryfall_id)
    printing = db.get(TrackedPrinting, key)
    if printing is None:
        raise HTTPException(status_code=404, detail="Printing is not being tracked.")
    cutoff = datetime.now(timezone.utc).date() - timedelta(days=days - 1)
    points = load_price_history_by_printing(db, [key], cutoff).get(key, [])
    return {
        "printing": {"id": key, "name": printing.name, "set_code": printing.set_code, "collector_number": printing.collector_number},
        "provider": points[-1].provider if points else "Scryfall",
        "price_source": points[-1].price_source if points else "TCGplayer-reported market prices",
        "currency": "USD",
        "history_note": "MTGJSON TCGplayer retail USD history is preferred per printing; Cardbase raw history is fallback only when MTGJSON history is unavailable; same-day Scryfall snapshots remain authoritative.",
        "points": [{
            "date": point.observed_on.isoformat(),
            "captured_at": point.captured_at.isoformat(),
            "market": float(point.market_usd) if point.market_usd is not None else None,
            "foil": float(point.foil_usd) if point.foil_usd is not None else None,
            "etched": float(point.etched_usd) if point.etched_usd is not None else None,
            "provider": point.provider,
            "price_source": point.price_source,
        } for point in points],
    }



RESEARCH_FEEDS = [
    ("MTGStocks", "https://api.mtgstocks.com/news/feed"),
    ("MTGGoldfish", "https://www.mtggoldfish.com/feed"),
]


def _plain_text(value: str | None) -> str:
    if not value:
        return ""
    cleaned = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", html.unescape(cleaned)).strip()


def _research_category(text: str) -> str:
    lowered = text.lower()
    if any(word in lowered for word in ("unban", "banned", "ban announcement", "b&r")):
        return "format_change"
    if any(word in lowered for word in ("reprint", "reprinted", "reprint set")):
        return "reprint_watch"
    if any(word in lowered for word in ("spoiler", "preview", "new set", "release")):
        return "set_news"
    if any(word in lowered for word in ("price spike", "price trend", "weekly winners", "weekly losers", "market movers")):
        return "price_report"
    if any(word in lowered for word in ("commander", "edh", "deck tech")):
        return "commander_demand"
    return "market_commentary"


@router.post("/research/collect", dependencies=[Depends(require_ingestion_token)])
async def collect_market_research(
    limit: int = Query(default=10, ge=1, le=30),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    tracked_rows = list(db.scalars(
        select(TrackedPrinting).where(TrackedPrinting.active.is_(True)).order_by(TrackedPrinting.name.asc()).limit(2000)
    ).all())
    tracked_names = list(dict.fromkeys(row.name for row in tracked_rows))
    printings_by_name: dict[str, list[dict[str, str]]] = {}
    for row in tracked_rows:
        printings_by_name.setdefault(row.name.casefold().strip(), []).append({"scryfall_id": row.scryfall_id, "name": row.name, "set_code": row.set_code or ""})
    articles: list[dict[str, Any]] = []
    errors: list[str] = []
    headers = {"User-Agent": "MERX-MTG-Research/0.3", "Accept": "application/rss+xml, application/xml, text/xml"}
    async with httpx.AsyncClient(timeout=12, headers=headers, follow_redirects=True) as client:
        for source, feed_url in RESEARCH_FEEDS:
            try:
                response = await client.get(feed_url)
                response.raise_for_status()
                root = ET.fromstring(response.text)
                entries = root.findall(".//item")
                if not entries:
                    entries = root.findall(".//{http://www.w3.org/2005/Atom}entry")
                for entry in entries[:limit * 3]:
                    def field(*paths: str) -> str:
                        for path in paths:
                            node = entry.find(path)
                            if node is not None:
                                if path.endswith("link") and node.attrib.get("href"):
                                    return str(node.attrib["href"])
                                if node.text:
                                    return node.text
                        return ""
                    title = _plain_text(field("title", "{http://www.w3.org/2005/Atom}title"))
                    link = field("link", "{http://www.w3.org/2005/Atom}link")
                    description = _plain_text(field("description", "summary", "{http://www.w3.org/2005/Atom}summary", "{http://purl.org/rss/1.0/modules/content/}encoded"))
                    published = field("pubDate", "published", "updated", "{http://www.w3.org/2005/Atom}published", "{http://www.w3.org/2005/Atom}updated")
                    if not title or not link:
                        continue
                    searchable = (title + " " + description).casefold()
                    title_matches: list[str] = []
                    body_matches: list[str] = []
                    for name in tracked_names:
                        normalized = name.strip()
                        if len(normalized) < 4:
                            continue
                        pattern = r"(?<![\w])" + re.escape(normalized.casefold()) + r"(?![\w])"
                        if re.search(pattern, title.casefold()):
                            title_matches.append(normalized)
                        elif re.search(pattern, searchable):
                            body_matches.append(normalized)
                    cards = list(dict.fromkeys(title_matches + body_matches))[:12]
                    matched_printings = [printing for card_name in cards for printing in printings_by_name.get(card_name.casefold().strip(), [])]
                    articles.append({
                        "title": title,
                        "url": link.strip(),
                        "source": source,
                        "published_at": published.strip() if published else None,
                        "summary": description[:520] if description else "Open the source article for the full research and market context.",
                        "category": _research_category(title + " " + description),
                        "matched_cards": cards,
                        "matched_printings": matched_printings,
                        "match_type": "title_mention" if title_matches else "body_mention" if body_matches else "no_collection_match",
                        "catalyst_label": "Potential catalyst" if cards else "Market research",
                    })
            except Exception as exc:
                errors.append(source + ": " + str(exc)[:180])
    def published_timestamp(value: str | None) -> float:
        if not value:
            return 0.0
        try:
            return parsedate_to_datetime(value).timestamp()
        except (TypeError, ValueError, OverflowError):
            try:
                return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
            except (TypeError, ValueError, OverflowError):
                return 0.0

    articles.sort(key=lambda item: published_timestamp(item.get("published_at")), reverse=True)

    # Archive each feed item idempotently. first_seen_at is MERX observation time,
    # never backdated to publication time, so prospective outcomes remain honest.
    archived = 0
    seen_hashes: set[str] = set()
    for article in articles:
        url = str(article["url"]).strip()
        url_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()
        if url_hash in seen_hashes:
            continue
        seen_hashes.add(url_hash)
        existing = db.get(NewsEvent, url_hash)
        published_at = None
        raw_published = article.get("published_at")
        if raw_published:
            try:
                published_at = parsedate_to_datetime(raw_published)
            except (TypeError, ValueError, OverflowError):
                try:
                    published_at = datetime.fromisoformat(str(raw_published).replace("Z", "+00:00"))
                except (TypeError, ValueError, OverflowError):
                    published_at = None
            if published_at and published_at.tzinfo is None:
                published_at = published_at.replace(tzinfo=timezone.utc)
        if existing is None:
            db.add(NewsEvent(
                url_hash=url_hash, url=url, source=article["source"], title=article["title"][:700],
                summary=article.get("summary", ""), category=article["category"], published_at=published_at,
                first_seen_at=utc_now(), matched_printings=article.get("matched_printings", []),
                match_type=article.get("match_type", "no_collection_match"),
            ))
            archived += 1
        else:
            # Refresh matching against the current collection without changing first-seen time.
            existing.matched_printings = article.get("matched_printings", [])
            existing.match_type = article.get("match_type", "no_collection_match")
            existing.category = article["category"]
    if articles:
        db.commit()
    archived_total = int(db.scalar(select(func.count()).select_from(NewsEvent)) or 0)
    return {
        "sources": [source for source, _ in RESEARCH_FEEDS],
        "tracked_names_checked": len(tracked_names),
        "new_events_archived": archived,
        "total_archived_events": archived_total,
        "archive_note": "first_seen_at records when MERX first observed an item; older publication dates are not treated as historical market observations.",
        "articles": articles[:limit],
        "feed_errors": errors,
        "note": "Article mentions are research leads, not proof of causation. A card is matched only when its exact tracked market-universe name appears in the article title or summary.",
    }



@router.get("/research")
def get_market_research(
    limit: int = Query(default=10, ge=1, le=30),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return the persisted research archive without making external requests or writes."""
    events = list(db.scalars(
        select(NewsEvent).order_by(NewsEvent.first_seen_at.desc()).limit(limit)
    ).all())
    articles = []
    for event in events:
        matched_printings = event.matched_printings if isinstance(event.matched_printings, list) else []
        matched_cards = list(dict.fromkeys(
            str(ref.get("name") or "").strip()
            for ref in matched_printings
            if isinstance(ref, dict) and ref.get("name")
        ))
        articles.append({
            "title": event.title,
            "url": event.url,
            "source": event.source,
            "published_at": event.published_at.isoformat() if event.published_at else None,
            "summary": event.summary or "",
            "category": event.category,
            "matched_cards": matched_cards,
            "matched_printings": matched_printings,
            "match_type": event.match_type,
            "catalyst_label": "Potential catalyst" if matched_cards else "Market research",
        })
    archived_total = int(db.scalar(select(func.count()).select_from(NewsEvent)) or 0)
    return {
        "sources": [source for source, _ in RESEARCH_FEEDS],
        "tracked_names_checked": 0,
        "new_events_archived": 0,
        "total_archived_events": archived_total,
        "archive_note": "first_seen_at records when Vectra Optima first observed an item; older publication dates are not treated as historical market observations.",
        "articles": articles,
        "feed_errors": [],
        "note": "Read-only view of previously collected research. Article mentions are leads, not proof of causation.",
        "collection_status": "read_only",
    }


@router.get("/catalysts/evaluation")
def evaluate_news_catalysts(
    limit: int = Query(default=500, ge=1, le=2000),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Measure observed price changes after MERX first discovers matched news events."""
    horizons = (1, 7, 14, 30)
    events = list(db.scalars(
        select(NewsEvent).where(NewsEvent.match_type.in_(("title_mention", "body_mention")))
        .order_by(NewsEvent.first_seen_at.desc()).limit(limit)
    ).all())

    # Fetch all usable observations for this event window in one query. The
    # previous per-event/per-printing query pattern multiplied DB round trips.
    matched_ids = {
        str(ref.get("scryfall_id"))
        for event in events
        for ref in (event.matched_printings if isinstance(event.matched_printings, list) else [])
        if isinstance(ref, dict) and ref.get("scryfall_id")
    }
    observations_by_printing: dict[str, list[PriceObservation]] = {}
    if events and matched_ids:
        earliest_seen = min(event.first_seen_at for event in events)
        rows = db.scalars(
            select(PriceObservation).where(
                PriceObservation.scryfall_id.in_(matched_ids),
                PriceObservation.captured_at >= earliest_seen,
                or_(PriceObservation.market_usd.is_not(None), PriceObservation.foil_usd.is_not(None), PriceObservation.etched_usd.is_not(None)),
            ).order_by(PriceObservation.scryfall_id.asc(), PriceObservation.captured_at.asc())
        ).all()
        for row in rows:
            observations_by_printing.setdefault(row.scryfall_id, []).append(row)

    def utc_timestamp(value: datetime) -> float:
        normalized = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
        return normalized.timestamp()

    finish_fields = {"normal": "market_usd", "foil": "foil_usd", "etched": "etched_usd"}
    finish_by_printing = {
        printing_id: build_canonical_market_series(history)["finish"]
        for printing_id, history in observations_by_printing.items()
    }
    price_field_by_printing = {
        printing_id: finish_fields.get(finish)
        for printing_id, finish in finish_by_printing.items()
    }

    def usable_price(row: PriceObservation, field: str | None) -> float | None:
        if field is None:
            return None
        value = getattr(row, field, None)
        try:
            parsed = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return parsed if math.isfinite(parsed) and parsed > 0 else None

    usable_rows_by_printing = {
        printing_id: [
            row for row in rows
            if usable_price(row, price_field_by_printing.get(printing_id)) is not None
        ]
        for printing_id, rows in observations_by_printing.items()
    }
    timestamp_cache = {
        printing_id: [utc_timestamp(row.captured_at) for row in rows]
        for printing_id, rows in usable_rows_by_printing.items()
    }
    outcomes: dict[int, list[dict[str, Any]]] = {h: [] for h in horizons}
    category_outcomes: dict[str, dict[int, list[float]]] = {}

    for event in events:
        matched = event.matched_printings if isinstance(event.matched_printings, list) else []
        event_timestamp = utc_timestamp(event.first_seen_at)
        for printing_ref in matched:
            if not isinstance(printing_ref, dict):
                continue
            printing_id = printing_ref.get("scryfall_id")
            if not printing_id:
                continue
            printing_key = str(printing_id)
            rows = usable_rows_by_printing.get(printing_key, [])
            field = price_field_by_printing.get(printing_key)
            finish = finish_by_printing.get(printing_key)
            timestamps = timestamp_cache.get(printing_key, [])
            baseline_index = bisect_left(timestamps, event_timestamp)
            if baseline_index >= len(rows):
                continue
            baseline = rows[baseline_index]
            baseline_price = usable_price(baseline, field)
            if baseline_price is None or baseline_price <= 0:
                continue

            for horizon in horizons:
                target_timestamp = event_timestamp + horizon * 86400
                outcome_index = bisect_left(timestamps, target_timestamp)
                if outcome_index >= len(rows):
                    continue
                outcome = rows[outcome_index]
                outcome_price = usable_price(outcome, field)
                if outcome_price is None:
                    continue
                change_pct = round((outcome_price / baseline_price - 1) * 100, 2)
                sample = {
                    "event_id": event.url_hash,
                    "title": event.title,
                    "source": event.source,
                    "category": event.category,
                    "first_seen_at": event.first_seen_at.isoformat(),
                    "printing_id": str(printing_id),
                    "card_name": printing_ref.get("name", ""),
                    "price_finish": finish,
                    "baseline_date": baseline.observed_on.isoformat(),
                    "outcome_date": outcome.observed_on.isoformat(),
                    "baseline_price": baseline_price,
                    "outcome_price": outcome_price,
                    "change_pct": change_pct,
                }
                outcomes[horizon].append(sample)
                category_outcomes.setdefault(event.category, {}).setdefault(horizon, []).append(change_pct)

    summaries = {}
    for horizon, samples in outcomes.items():
        changes = [sample["change_pct"] for sample in samples]
        summaries[str(horizon)] = {
            "samples": len(changes),
            "average_change_pct": round(sum(changes) / len(changes), 2) if changes else None,
            "median_change_pct": round(median(changes), 2) if changes else None,
            "positive_share_pct": round(sum(1 for value in changes if value > 0) / len(changes) * 100, 1) if changes else None,
            "negative_share_pct": round(sum(1 for value in changes if value < 0) / len(changes) * 100, 1) if changes else None,
        }
    by_category = {}
    for category, horizon_map in category_outcomes.items():
        by_category[category] = {
            str(horizon): {
                "samples": len(values),
                "average_change_pct": round(sum(values) / len(values), 2) if values else None,
                "positive_share_pct": round(sum(1 for value in values if value > 0) / len(values) * 100, 1) if values else None,
            }
            for horizon, values in horizon_map.items()
        }
    return {
        "events_checked": len(events),
        "events_with_matches": sum(1 for event in events if event.matched_printings),
        "horizons_days": list(horizons),
        "summary": summaries,
        "by_catalyst_category": by_category,
        "recent_samples": {str(h): samples[:25] for h, samples in outcomes.items()},
        "method": "Prospective observational analysis only. Baseline is the first usable price observation captured at or after MERX first-seen time; each horizon uses the first usable observation captured at or after that horizon. This is association, not proof of causation. Multiple articles mentioning the same printing may overlap.",
        "status": "collecting_outcomes" if not any(outcomes.values()) else "observations_available",
    }


def summarize_market_evaluations(
    evaluations: list[dict[str, Any]],
    tracked_printings_checked: int,
) -> dict[str, Any]:
    """Aggregate model and baseline metrics using matched sample denominators."""
    total = sum(item["evaluated_forecasts"] for item in evaluations)
    directional_total = sum(item["directional_samples"] for item in evaluations)
    correct = sum(item["directional_correct"] for item in evaluations)
    up_samples = sum(item.get("up_directional_samples", 0) for item in evaluations)
    up_correct = sum(item.get("up_directional_correct", 0) for item in evaluations)
    down_samples = sum(item.get("down_directional_samples", 0) for item in evaluations)
    down_correct = sum(item.get("down_directional_correct", 0) for item in evaluations)
    error_p80s = [
        item["forecast_error_p80_pct"]
        for item in evaluations
        if item.get("forecast_error_p80_pct") is not None
    ]

    weighted_errors = sum(
        (item["mean_absolute_error_pct"] or 0) * item["evaluated_forecasts"]
        for item in evaluations
    )
    weighted_zero_errors = sum(
        (item["zero_change_baseline_mae_pct"] or 0) * item["evaluated_forecasts"]
        for item in evaluations
    )
    momentum_total = sum(item.get("momentum_baseline_samples", 0) for item in evaluations)
    weighted_momentum_errors = sum(
        (item["momentum_baseline_mae_pct"] or 0) * item.get("momentum_baseline_samples", 0)
        for item in evaluations
    )
    weighted_paired_model_errors = sum(
        (item.get("paired_model_mae_vs_momentum_pct") or 0) * item.get("momentum_baseline_samples", 0)
        for item in evaluations
    )
    momentum_directional_total = sum(
        item.get("momentum_baseline_directional_samples", 0) for item in evaluations
    )
    momentum_directional_correct = sum(
        item.get("momentum_baseline_directional_correct", 0) for item in evaluations
    )

    model_mae = weighted_errors / total if total else None
    zero_mae = weighted_zero_errors / total if total else None
    momentum_mae = weighted_momentum_errors / momentum_total if momentum_total else None
    paired_model_mae = weighted_paired_model_errors / momentum_total if momentum_total else None
    beats_zero = model_mae < zero_mae if model_mae is not None and zero_mae is not None else None
    beats_momentum = (
        paired_model_mae < momentum_mae
        if paired_model_mae is not None and momentum_mae is not None
        else None
    )

    minimum_forecasts = 30
    minimum_directional_samples = 20
    if total < minimum_forecasts:
        reliability_status = "insufficient_sample"
    elif directional_total < minimum_directional_samples:
        reliability_status = "insufficient_directional_sample"
    elif momentum_total < minimum_forecasts:
        reliability_status = "insufficient_baseline_sample"
    elif beats_zero and beats_momentum:
        reliability_status = "candidate_for_monitoring"
    else:
        reliability_status = "baseline_not_beaten"

    candidates = sum(
        1 for item in evaluations
        if item.get("reliability_status") == "candidate_for_monitoring"
    )
    tier_names = ("under_1", "1_to_5", "5_to_20", "20_to_100", "100_plus")
    price_tier_summaries = []
    for tier_name in tier_names:
        tier_rows = [
            tier for item in evaluations
            for tier in item.get("price_tier_evaluations", [])
            if tier.get("tier") == tier_name
        ]
        tier_forecasts = sum(tier.get("evaluated_forecasts", 0) for tier in tier_rows)
        tier_directional = sum(tier.get("directional_samples", 0) for tier in tier_rows)
        tier_correct = sum(tier.get("directional_correct", 0) for tier in tier_rows)
        tier_momentum_samples = sum(tier.get("momentum_baseline_samples", 0) for tier in tier_rows)
        tier_model_error = sum((tier.get("mean_absolute_error_pct") or 0) * tier.get("evaluated_forecasts", 0) for tier in tier_rows)
        tier_zero_error = sum((tier.get("zero_change_baseline_mae_pct") or 0) * tier.get("evaluated_forecasts", 0) for tier in tier_rows)
        tier_momentum_error = sum((tier.get("momentum_baseline_mae_pct") or 0) * tier.get("momentum_baseline_samples", 0) for tier in tier_rows)
        tier_paired_model_error = sum((tier.get("paired_model_mae_vs_momentum_pct") or 0) * tier.get("momentum_baseline_samples", 0) for tier in tier_rows)
        tier_model_mae = tier_model_error / tier_forecasts if tier_forecasts else None
        tier_zero_mae = tier_zero_error / tier_forecasts if tier_forecasts else None
        tier_momentum_mae = tier_momentum_error / tier_momentum_samples if tier_momentum_samples else None
        tier_paired_model_mae = tier_paired_model_error / tier_momentum_samples if tier_momentum_samples else None
        tier_beats_zero = tier_model_mae < tier_zero_mae if tier_model_mae is not None and tier_zero_mae is not None else None
        tier_beats_momentum = tier_paired_model_mae < tier_momentum_mae if tier_paired_model_mae is not None and tier_momentum_mae is not None else None
        tier_status = (
            "insufficient_sample" if tier_forecasts < minimum_forecasts
            else "insufficient_directional_sample" if tier_directional < minimum_directional_samples
            else "insufficient_baseline_sample" if tier_momentum_samples < minimum_forecasts
            else "candidate_for_monitoring" if tier_beats_zero and tier_beats_momentum
            else "baseline_not_beaten"
        )
        price_tier_summaries.append({
            "tier": tier_name,
            "evaluated_forecasts": tier_forecasts,
            "directional_samples": tier_directional,
            "directional_accuracy_pct": round(tier_correct / tier_directional * 100, 1) if tier_directional else None,
            "momentum_baseline_samples": tier_momentum_samples,
            "mean_absolute_error_pct": round(tier_model_mae, 2) if tier_model_mae is not None else None,
            "zero_change_baseline_mae_pct": round(tier_zero_mae, 2) if tier_zero_mae is not None else None,
            "momentum_baseline_mae_pct": round(tier_momentum_mae, 2) if tier_momentum_mae is not None else None,
            "paired_model_mae_vs_momentum_pct": round(tier_paired_model_mae, 2) if tier_paired_model_mae is not None else None,
            "model_beats_zero_change_baseline": tier_beats_zero,
            "model_beats_momentum_baseline": tier_beats_momentum,
            "reliability_status": tier_status,
        })
    regime_names = ("low", "moderate", "high")
    volatility_regime_summaries = []
    for regime_name in regime_names:
        regime_rows = [regime for item in evaluations for regime in item.get("volatility_regime_evaluations", []) if regime.get("regime") == regime_name]
        regime_forecasts = sum(regime.get("evaluated_forecasts", 0) for regime in regime_rows)
        regime_directional = sum(regime.get("directional_samples", 0) for regime in regime_rows)
        regime_correct = sum(regime.get("directional_correct", 0) for regime in regime_rows)
        regime_momentum_samples = sum(regime.get("momentum_baseline_samples", 0) for regime in regime_rows)
        regime_model_error = sum((regime.get("mean_absolute_error_pct") or 0) * regime.get("evaluated_forecasts", 0) for regime in regime_rows)
        regime_zero_error = sum((regime.get("zero_change_baseline_mae_pct") or 0) * regime.get("evaluated_forecasts", 0) for regime in regime_rows)
        regime_momentum_error = sum((regime.get("momentum_baseline_mae_pct") or 0) * regime.get("momentum_baseline_samples", 0) for regime in regime_rows)
        regime_paired_model_error = sum((regime.get("paired_model_mae_vs_momentum_pct") or 0) * regime.get("momentum_baseline_samples", 0) for regime in regime_rows)
        regime_model_mae = regime_model_error / regime_forecasts if regime_forecasts else None
        regime_zero_mae = regime_zero_error / regime_forecasts if regime_forecasts else None
        regime_momentum_mae = regime_momentum_error / regime_momentum_samples if regime_momentum_samples else None
        regime_paired_model_mae = regime_paired_model_error / regime_momentum_samples if regime_momentum_samples else None
        regime_beats_zero = regime_model_mae < regime_zero_mae if regime_model_mae is not None and regime_zero_mae is not None else None
        regime_beats_momentum = regime_paired_model_mae < regime_momentum_mae if regime_paired_model_mae is not None and regime_momentum_mae is not None else None
        regime_status = (
            "insufficient_sample" if regime_forecasts < minimum_forecasts
            else "insufficient_directional_sample" if regime_directional < minimum_directional_samples
            else "insufficient_baseline_sample" if regime_momentum_samples < minimum_forecasts
            else "candidate_for_monitoring" if regime_beats_zero and regime_beats_momentum
            else "baseline_not_beaten"
        )
        volatility_regime_summaries.append({
            "regime": regime_name,
            "evaluated_forecasts": regime_forecasts,
            "directional_samples": regime_directional,
            "directional_accuracy_pct": round(regime_correct / regime_directional * 100, 1) if regime_directional else None,
            "momentum_baseline_samples": regime_momentum_samples,
            "mean_absolute_error_pct": round(regime_model_mae, 2) if regime_model_mae is not None else None,
            "zero_change_baseline_mae_pct": round(regime_zero_mae, 2) if regime_zero_mae is not None else None,
            "momentum_baseline_mae_pct": round(regime_momentum_mae, 2) if regime_momentum_mae is not None else None,
            "paired_model_mae_vs_momentum_pct": round(regime_paired_model_mae, 2) if regime_paired_model_mae is not None else None,
            "model_beats_zero_change_baseline": regime_beats_zero,
            "model_beats_momentum_baseline": regime_beats_momentum,
            "reliability_status": regime_status,
        })

    return {
        "horizon_days": 30,
        "tracked_printings_checked": tracked_printings_checked,
        "volatility_regime_evaluations": volatility_regime_summaries,
        "volatility_regime_method": "Each forecast is assigned using trailing daily-return standard deviation known at its forecast date: low below 2%, moderate 2% to below 5%, and high at least 5%. These exploratory bands are descriptive; each regime has independent sample gates and is compared with zero-change and paired momentum baselines.",
        "printings_with_backtest": len(evaluations),
        "printings_meeting_sample_threshold": sum(
            1 for item in evaluations
            if item.get("evaluated_forecasts", 0) >= minimum_forecasts
        ),
        "printings_candidate_for_monitoring": candidates,
        "evaluated_forecasts": total,
        "directional_samples": directional_total,
        "directional_accuracy_pct": round(correct / directional_total * 100, 1) if directional_total else None,
        "directional_coverage_pct": round(directional_total / total * 100, 1) if total else None,
        "up_directional_samples": up_samples,
        "up_directional_accuracy_pct": round(up_correct / up_samples * 100, 1) if up_samples else None,
        "down_directional_samples": down_samples,
        "down_directional_accuracy_pct": round(down_correct / down_samples * 100, 1) if down_samples else None,
        "forecast_error_p80_pct": round(median(error_p80s), 1) if error_p80s else None,
        "mean_absolute_error_pct": round(model_mae, 2) if model_mae is not None else None,
        "zero_change_baseline_mae_pct": round(zero_mae, 2) if zero_mae is not None else None,
        "zero_change_mae_lift_pct": round(zero_mae - model_mae, 2) if model_mae is not None and zero_mae is not None else None,
        "momentum_baseline_name": "7-day momentum linear carry-forward",
        "momentum_baseline_samples": momentum_total,
        "momentum_baseline_mae_pct": round(momentum_mae, 2) if momentum_mae is not None else None,
        "paired_model_mae_vs_momentum_pct": round(paired_model_mae, 2) if paired_model_mae is not None else None,
        "momentum_baseline_mae_lift_pct": round(momentum_mae - paired_model_mae, 2) if momentum_mae is not None and paired_model_mae is not None else None,
        "momentum_baseline_directional_samples": momentum_directional_total,
        "momentum_baseline_directional_accuracy_pct": round(momentum_directional_correct / momentum_directional_total * 100, 1) if momentum_directional_total else None,
        "model_beats_zero_change_baseline": beats_zero,
        "model_beats_momentum_baseline": beats_momentum,
        "reliability_status": reliability_status,
        "minimum_forecasts_for_monitoring": minimum_forecasts,
        "minimum_directional_samples_for_monitoring": minimum_directional_samples,
        "minimum_baseline_samples_for_monitoring": minimum_forecasts,
        "price_tier_evaluations": price_tier_summaries,
        "price_tier_method": "Each forecast is assigned using its as-of starting USD price, never the future outcome price. Tiers: under $1, $1–5, $5–20, $20–100, and $100+. Each tier is compared with zero-change and paired momentum baselines; sample gates apply independently per tier.",
        "method": "Price-only walk-forward retrospective evaluation using earlier dated USD price observations. Each outcome is bounded to the requested 30-day horizon plus at most 7 days. The momentum baseline carries the prior 7-day percentage change forward linearly to the forecast horizon. Model and momentum MAE are compared on identical paired samples. Adjacent forecast windows overlap, so results are descriptive rather than independent-trial significance estimates. News is not replayed because historical catalyst snapshots are not yet archived. Historical fit is not a guarantee of future performance.",
        "per_printing": sorted(evaluations, key=lambda item: item["evaluated_forecasts"], reverse=True)[:50],
        "status": "ready" if total else "collecting_history",
    }


@router.get("/evaluation")
def evaluate_market_model(
    days: int = Query(default=365, ge=60, le=1825),
    limit: int = Query(default=200, ge=1, le=500),
    include_breakout_backtest: bool = False,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Retrospective walk-forward evaluation using only earlier dated price observations."""
    cutoff = datetime.now(timezone.utc).date() - timedelta(days=days - 1)
    tracked = list(db.scalars(
        select(TrackedPrinting)
        .where(
            TrackedPrinting.active.is_(True),
            TrackedPrinting.scope == "market",
        )
        .order_by(TrackedPrinting.last_seen_at.desc())
        .limit(limit)
    ).all())
    evaluations = []
    breakout_evaluations = []
    histories = load_price_history_by_printing(db, [item.scryfall_id for item in tracked], cutoff)
    for printing in tracked:
        rows = histories.get(printing.scryfall_id, [])
        series = build_canonical_market_series(rows)
        result = backtest_price_series(printing.name, series["points"], horizon_days=30)
        if include_breakout_backtest:
            breakout_result = backtest_breakout_series(printing.name, series["points"])
            if breakout_result.get("candidate_observations"):
                breakout_evaluations.append(breakout_result)
        if result["evaluated_forecasts"]:
            result["printing_id"] = printing.scryfall_id
            result["set_code"] = printing.set_code
            evaluations.append(result)
    summary = summarize_market_evaluations(evaluations, len(tracked))
    if include_breakout_backtest:
        summary["breakout_backtest"] = summarize_breakout_backtests(breakout_evaluations, len(tracked))
    return summary


def load_catalyst_category_priors(db: Session, min_samples: int = 5) -> dict[str, dict[str, float]]:
    """Estimate category-level 7-day price outcomes using only prospectively archived events."""
    events = list(db.scalars(
        select(NewsEvent).where(NewsEvent.match_type.in_(("title_mention", "body_mention")))
        .order_by(NewsEvent.first_seen_at.desc()).limit(500)
    ).all())
    matched_ids = {
        str(ref.get("scryfall_id"))
        for event in events
        for ref in (event.matched_printings if isinstance(event.matched_printings, list) else [])
        if isinstance(ref, dict) and ref.get("scryfall_id")
    }
    if not events or not matched_ids:
        return {}
    earliest = min(event.first_seen_at for event in events)
    rows = db.scalars(
        select(PriceObservation).where(
            PriceObservation.scryfall_id.in_(matched_ids),
            PriceObservation.captured_at >= earliest,
            or_(PriceObservation.market_usd.is_not(None), PriceObservation.foil_usd.is_not(None), PriceObservation.etched_usd.is_not(None)),
        ).order_by(PriceObservation.scryfall_id.asc(), PriceObservation.captured_at.asc())
    ).all()
    by_printing: dict[str, list[PriceObservation]] = {}
    for row in rows:
        by_printing.setdefault(row.scryfall_id, []).append(row)
    def stamp(value: datetime) -> float:
        normalized = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
        return normalized.timestamp()
    finish_fields = {
        "normal": "market_usd",
        "foil": "foil_usd",
        "etched": "etched_usd",
    }
    price_field_by_printing = {
        printing_id: finish_fields.get(build_canonical_market_series(history)["finish"])
        for printing_id, history in by_printing.items()
    }

    def price(row: PriceObservation, field: str | None) -> float | None:
        if field is None:
            return None
        value = getattr(row, field, None)
        try:
            parsed = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return parsed if math.isfinite(parsed) and parsed > 0 else None

    usable_history_by_printing = {
        printing_id: [
            row for row in history
            if price(row, price_field_by_printing.get(printing_id)) is not None
        ]
        for printing_id, history in by_printing.items()
    }

    samples: dict[str, list[float]] = {}
    for event in events:
        event_time = stamp(event.first_seen_at)
        for ref in (event.matched_printings if isinstance(event.matched_printings, list) else []):
            if not isinstance(ref, dict) or not ref.get("scryfall_id"):
                continue
            printing_id = str(ref["scryfall_id"])
            history = usable_history_by_printing.get(printing_id, [])
            field = price_field_by_printing.get(printing_id)
            times = [stamp(row.captured_at) for row in history]
            baseline_i = bisect_left(times, event_time)
            outcome_i = bisect_left(times, event_time + 7 * 86400)
            if baseline_i >= len(history) or outcome_i >= len(history):
                continue
            baseline, outcome = price(history[baseline_i], field), price(history[outcome_i], field)
            if baseline is None or outcome is None or baseline <= 0:
                continue
            samples.setdefault(event.category, []).append((outcome / baseline - 1) * 100)
    priors: dict[str, dict[str, float]] = {}
    for category, values in samples.items():
        if len(values) >= min_samples:
            priors[category] = {
                "samples": len(values),
                "average_change_pct": round(sum(values) / len(values), 2),
                "positive_share_pct": round(sum(1 for value in values if value > 0) / len(values) * 100, 1),
            }
    return priors


def build_market_signals_payload(db: Session, limit: int = 15, days: int = 90) -> dict[str, Any]:
    """Compute a compact, side-balanced shortlist without persisting side effects."""
    limit = max(1, min(int(limit), 15))
    as_of_date = datetime.now(timezone.utc).date()
    # The 90-day range classifier needs its historical anchor, while the
    # adaptive 30-day model needs enough matured weekly forecast origins and a
    # later holdout segment. Keep a 240-day window plus a short feed-gap buffer.
    cutoff = as_of_date - timedelta(days=max(int(days), 240) + 7)
    total_market_printings = int(db.scalar(
        select(func.count()).select_from(TrackedPrinting).where(
            TrackedPrinting.active.is_(True),
            TrackedPrinting.scope == "market",
        )
    ) or 0)
    analysis_window = market_analysis_window(total_market_printings, as_of_date)
    tracked = list(db.scalars(
        select(TrackedPrinting)
        .where(
            TrackedPrinting.active.is_(True),
            TrackedPrinting.scope == "market",
        )
        # last_seen_at is refreshed for every discovered row during ingestion,
        # so it cannot fairly order a large universe. Stable creation ordering
        # plus a daily rotating offset prevents the same first 2,000 IDs from
        # monopolizing analysis forever while keeping each request bounded.
        .order_by(TrackedPrinting.created_at.desc(), TrackedPrinting.scryfall_id.asc())
        .offset(analysis_window["offset"])
        .limit(analysis_window["window_size"])
    ).all())
    signals = []
    histories = load_price_history_by_printing(db, [item.scryfall_id for item in tracked], cutoff)
    for printing in tracked:
        observations = histories.get(printing.scryfall_id, [])
        series = build_canonical_market_series(observations)
        signal = evaluate_price_series(printing.name, series["points"], as_of_date)
        adaptive = adaptive_walk_forward_forecast(series["points"], as_of_date, horizon_days=30)
        signal["prediction_engine"] = adaptive
        if signal.get("status") == "forecast" and adaptive.get("engine_status") == "active":
            # Use the walk-forward ensemble only after it has enough matured
            # outcomes. Until then retain the conservative legacy estimate and
            # expose an explicit warm-up state instead of implying calibration.
            signal["price_only_projected_change_pct"] = signal.get("projected_change_pct")
            signal["projected_change_pct"] = adaptive["predicted_change_pct"]
            signal["projected_price"] = adaptive["predicted_price"]
            signal["signal"] = (
                "upside_watch" if adaptive["predicted_change_pct"] >= 4.0
                else "downside_watch" if adaptive["predicted_change_pct"] <= -4.0
                else "neutral"
            )
            signal["method"] = "Adaptive walk-forward ensemble (trend, mean reversion, flat baseline), with empirical residual range; news applied separately."
        signal.update(measure_price_data_quality(series["points"], as_of_date))
        signal["price_finish"] = series["finish"]
        signal["input_watermark"] = series["input_watermark"]
        signal["printing_id"] = printing.scryfall_id
        signal["set_code"] = printing.set_code
        signal["scope"] = printing.scope
        signals.append(signal)

    # Attach exact Oracle-level supply metrics only when the Scryfall supply
    # collector has verified them. A count of locally known printings is not
    # presented as the total number of printings.
    printing_ids = [item.scryfall_id for item in tracked]
    supply_rows = db.execute(
        select(
            CardPrintingProfile.scryfall_id,
            CardPrintingProfile.oracle_id,
            CardPrintingProfile.rarity,
            CardPrintingProfile.finishes,
            CardPrintingProfile.frame_effects,
            CardPrintingProfile.promo,
            CardPrintingProfile.released_at,
            CardOracleProfile.type_line,
            CardOracleProfile.oracle_text,
            CardOracleProfile.color_identity,
            CardOracleProfile.edhrec_rank,
            CardOracleProfile.printings_count,
            CardOracleProfile.recent_printings_365d,
            CardOracleProfile.supply_checked_at,
            CardCollectibleProfile.full_art,
            CardCollectibleProfile.textless,
            CardCollectibleProfile.variation,
            CardCollectibleProfile.security_stamp,
            CardCollectibleProfile.promo_types,
        )
        .outerjoin(CardOracleProfile, CardOracleProfile.oracle_id == CardPrintingProfile.oracle_id)
        .outerjoin(CardCollectibleProfile, CardCollectibleProfile.scryfall_id == CardPrintingProfile.scryfall_id)
        .where(CardPrintingProfile.scryfall_id.in_(printing_ids))
    ).all() if printing_ids else []
    supply_by_printing = {row.scryfall_id: row for row in supply_rows}
    now = utc_now()
    oracle_ids = {row.oracle_id for row in supply_rows if row.oracle_id}
    cultural_by_oracle: dict[str, list[dict[str, Any]]] = {}
    if oracle_ids:
        cultural_rows = db.execute(
            select(
                CardCulturalSignal.oracle_id,
                CardCulturalSignal.source,
                CardCulturalSignal.published_at,
                CardCulturalSignal.observed_at,
                CardCulturalSignal.engagement_count,
                CardCulturalSignal.mention_count,
                CardCulturalSignal.sentiment,
                CardCulturalSignal.evidence_confidence,
                CardCulturalSignal.metadata_json,
            ).where(
                CardCulturalSignal.oracle_id.in_(oracle_ids),
                func.coalesce(CardCulturalSignal.published_at, CardCulturalSignal.observed_at) >= now - timedelta(days=30),
            )
        ).all()
        for row in cultural_rows:
            cultural_by_oracle.setdefault(row.oracle_id, []).append({
                "source": row.source,
                "published_at": row.published_at,
                "observed_at": row.observed_at,
                "engagement_count": row.engagement_count,
                "mention_count": row.mention_count,
                "sentiment": row.sentiment,
                "evidence_confidence": row.evidence_confidence,
                "metadata_json": row.metadata_json,
            })
    for item in signals:
        supply = supply_by_printing.get(item.get("printing_id"))
        checked_at = supply.supply_checked_at if supply is not None else None
        if checked_at is not None and checked_at.tzinfo is None:
            checked_at = checked_at.replace(tzinfo=timezone.utc)
        fresh = checked_at is not None and checked_at >= now - timedelta(days=30)
        item["oracle_id"] = supply.oracle_id if supply is not None else None
        item["printing_released_at"] = supply.released_at.isoformat() if supply is not None and supply.released_at else None
        item["oracle_type_line"] = supply.type_line if supply is not None else None
        item["oracle_text"] = supply.oracle_text if supply is not None else None
        item["oracle_color_identity"] = supply.color_identity if supply is not None else None
        item["printing_rarity"] = supply.rarity if supply is not None else None
        item["printing_finishes"] = supply.finishes if supply is not None else []
        item["printing_frame_effects"] = supply.frame_effects if supply is not None else []
        item["printing_promo"] = bool(supply.promo) if supply is not None else False
        item["collectible_full_art"] = bool(supply.full_art) if supply is not None else False
        item["collectible_textless"] = bool(supply.textless) if supply is not None else False
        item["collectible_variation"] = bool(supply.variation) if supply is not None else False
        item["collectible_security_stamp"] = supply.security_stamp if supply is not None else None
        item["collectible_promo_types"] = supply.promo_types if supply is not None else []
        item["edhrec_rank"] = supply.edhrec_rank if supply is not None else None
        item["printings_count"] = supply.printings_count if fresh else None
        item["recent_printings_365d"] = supply.recent_printings_365d if fresh else None
        item["supply_checked_at"] = checked_at.isoformat() if checked_at is not None else None
        item["supply_data_fresh"] = bool(fresh)
        cultural_evidence = cultural_by_oracle.get(item.get("oracle_id"), [])
        item.update(score_cultural_evidence(cultural_evidence, now))
        item.update(score_adoption_evidence(cultural_evidence, now))

    research = get_market_research(limit=30, db=db)
    articles = research.get("articles", [])
    catalyst_priors = load_catalyst_category_priors(db)
    for item in signals:
        apply_news_catalysts(item, articles, item["name"], as_of_date, catalyst_priors)
        adaptive = item.get("prediction_engine")
        if isinstance(adaptive, dict) and adaptive.get("engine_status") == "active":
            item["prediction_engine"] = shift_empirical_interval(
                adaptive,
                float(item.get("latest_price") or 0),
                float(item.get("news_catalyst_score") or 0),
            )
        classify_market_opportunity(item)
        item["market_segment"] = classify_market_segment(item)

    # Discover older, accessible cards whose mechanics match recently released
    # Commander cards. This is a separate early-watch lane, not a forecast
    # adjustment. The current run is bounded to the rotating market analysis
    # window; complete-catalog coverage requires the separate bulk index.
    commander_rows = db.execute(
        select(
            CardOracleProfile.oracle_id,
            CardOracleProfile.name,
            CardOracleProfile.type_line,
            CardOracleProfile.oracle_text,
            CardOracleProfile.color_identity,
            CardPrintingProfile.released_at,
        )
        .join(CardPrintingProfile, CardPrintingProfile.oracle_id == CardOracleProfile.oracle_id)
        .where(
            CardPrintingProfile.released_at >= as_of_date - timedelta(days=180),
            CardPrintingProfile.reprint.is_(False),
            or_(
                CardOracleProfile.type_line.ilike("%legendary creature%"),
                CardOracleProfile.oracle_text.ilike("%can be your commander%"),
            ),
        )
        .order_by(CardPrintingProfile.released_at.desc())
        .limit(1000)
    ).all()
    recent_commanders = []
    seen_commander_ids: set[str] = set()
    for row in commander_rows:
        if not row.oracle_id or row.oracle_id in seen_commander_ids:
            continue
        seen_commander_ids.add(row.oracle_id)
        recent_commanders.append({
            "name": row.name,
            "oracle_id": row.oracle_id,
            "type_line": row.type_line or "",
            "oracle_text": row.oracle_text or "",
            "color_identity": row.color_identity if isinstance(row.color_identity, list) else None,
            "released_at": row.released_at.isoformat() if row.released_at else None,
        })
        if len(recent_commanders) >= 100:
            break

    commander_candidate_rows = []
    for item in signals:
        supply = supply_by_printing.get(item.get("printing_id"))
        if supply is None or not supply.oracle_id or not supply.released_at:
            continue
        commander_candidate_rows.append({
            "signal": item,
            "card": {
                "name": item.get("name"),
                "oracle_id": supply.oracle_id,
                "type_line": supply.type_line or "",
                "oracle_text": supply.oracle_text or "",
                "color_identity": supply.color_identity if isinstance(supply.color_identity, list) else None,
            },
            "released_at": supply.released_at.isoformat(),
            "is_older_than_one_year": supply.released_at <= as_of_date - timedelta(days=365),
        })
    commander_synergy_candidates = discover_commander_synergy_candidates(
        recent_commanders,
        commander_candidate_rows,
        now.isoformat(),
        limit=limit,
        minimum_score=50,
    )

    user_tracked_count = int(db.scalar(
        select(func.count()).select_from(TrackedPrinting).where(
            TrackedPrinting.active.is_(True),
            TrackedPrinting.scope == "user",
        )
    ) or 0)
    forecasts = [item for item in signals if item.get("status") == "forecast"]
    market_coverage = summarize_market_coverage(total_market_printings, signals, forecasts)
    market_coverage.update({
        "analysis_window_index": analysis_window["window_index"] + 1,
        "analysis_window_count": analysis_window["window_count"],
        "analysis_window_printings": analysis_window["window_printings"],
        "analysis_window_offset": analysis_window["offset"],
        "analysis_rotation_explanation": (
            "The market universe is analyzed in deterministic daily windows of up to 2,000 printings. "
            "Newer discoveries are analyzed first; older catalog slices rotate through subsequent days. "
            "Each active printing receives a turn within one rotation cycle; coverage percentages in this response describe only the current window."
        ),
    })
    insufficient_reasons: dict[str, int] = {}
    for item in signals:
        if item.get("status") != "forecast":
            reason = str(item.get("reason") or "Unknown data-quality issue")
            insufficient_reasons[reason] = insufficient_reasons.get(reason, 0) + 1
    selected_groups = select_market_candidates(forecasts, per_direction=limit)
    selected_upside = selected_groups["upside"]
    selected_downside = selected_groups["downside"]
    breakout_groups = select_breakout_candidates(forecasts, per_segment=limit)
    trade_watchlists = select_trade_watchlists(forecasts, limit=limit)
    selected_breakouts = breakout_groups["ordinary"]
    selected_premium = breakout_groups["premium"]
    selected_provisional = breakout_groups["provisional"]
    # Actual market movers are deliberately separate from forecast/opportunity lanes.
    # Require fresh, adequately covered price history and exclude detected price anomalies.
    # Premium treatments are shown in their own collector segment so they cannot dominate
    # ordinary playable-card percentage movers.
    mover_periods = {"7d": ("change_7d_pct", 3), "30d": ("change_30d_pct", 7), "90d": ("change_90d_pct", 15)}
    market_movers: dict[str, Any] = {}
    for period, (change_key, minimum_points) in mover_periods.items():
        eligible = []
        for item in forecasts:
            change = item.get(change_key)
            if change is None or item.get("latest_price") is None:
                continue
            if int(item.get("price_observation_age_days") or 0) > 3:
                continue
            if float(item.get("price_data_quality_score") or 0) < 65:
                continue
            if item.get("price_spike_anomaly"):
                continue
            if int(item.get("price_observations_7d" if period == "7d" else "price_observations_30d") or 0) < minimum_points:
                continue
            if period == "90d" and int(item.get("history_days") or 0) < 80:
                continue
            latest = float(item["latest_price"])
            start_price = latest / (1.0 + float(change) / 100.0) if (1.0 + float(change) / 100.0) > 0 else None
            if start_price is None or not math.isfinite(start_price) or start_price <= 0:
                continue
            mover = dict(item)
            mover["mover_period_days"] = int(period[:-1])
            mover["mover_change_pct"] = round(float(change), 1)
            mover["mover_start_price"] = round(start_price, 2)
            mover["mover_change_usd"] = round(latest - start_price, 2)
            eligible.append(mover)
        ordinary = [item for item in eligible if item.get("market_segment") != "premium_collector"]
        premium = [item for item in eligible if item.get("market_segment") == "premium_collector"]
        market_movers[period] = {
            "gainers": sorted((item for item in ordinary if item["mover_change_pct"] > 0), key=lambda item: item["mover_change_pct"], reverse=True)[:15],
            "losers": sorted((item for item in ordinary if item["mover_change_pct"] < 0), key=lambda item: item["mover_change_pct"])[:15],
            "premium_gainers": sorted((item for item in premium if item["mover_change_pct"] > 0), key=lambda item: item["mover_change_pct"], reverse=True)[:15],
            "premium_losers": sorted((item for item in premium if item["mover_change_pct"] < 0), key=lambda item: item["mover_change_pct"])[:15],
        }

    # Keep existing daily snapshot volume unchanged until the historical archive is enabled.
    selected = selected_upside + selected_downside
    return {
        "provider": "MTGJSON TCGplayer history + Scryfall daily snapshots; Cardbase fallback where MTGJSON is unavailable",
        "price_source": "TCGplayer retail USD (MTGJSON AllPrices; Cardbase fallback for unimported printings; Scryfall daily snapshots)",
        "currency": "USD",
        "model_version": MARKET_FORECAST_MODEL_VERSION,
        "horizon_days": 30,
        "tracked": len(tracked),
        "user_tracked": user_tracked_count,
        "market_universe": total_market_printings,
        "market_coverage": market_coverage,
        "forecast_ready": len(forecasts),
        "candidate_policy": "up to 15 near-term upside and downside forecasts, plus separate Commander-synergy discovery, ordinary-card breakout, premium-collector, buy-the-dip recovery, and sell-on-spike exit-review lanes; all strategy scores are watchlist heuristics, not trade instructions or return forecasts",
        "candidate_counts": {"upside": len(selected_upside), "downside": len(selected_downside), "commander_synergy": len(commander_synergy_candidates), "breakout": len(selected_breakouts), "breakout_provisional": len(selected_provisional), "premium_collector": len(selected_premium), "buy_the_dip": len(trade_watchlists["buy_the_dip"]), "sell_on_spike": len(trade_watchlists["sell_on_spike"]), "premium_spike_exit": len(trade_watchlists["premium_spike_exit"])},
        "insufficient_data": len(signals) - len(forecasts),
        "insufficient_data_reasons": insufficient_reasons,
        "methodology": "The 30-day forecast uses 7-day and 30-day momentum/trend agreement adjusted for realized volatility. A 90-day trend helps distinguish a temporary pullback from persistent weakness when classifying downside candidates. MTGJSON TCGplayer retail USD history is preferred per printing; Cardbase raw history is fallback only when MTGJSON history is unavailable, and same-day Scryfall snapshots remain authoritative; a conservative recency-weighted news context overlay is applied. Forecasts require at least 7 observations across 7 calendar days. Printing counts are exact Scryfall distinct-printing counts when recently verified; EDHREC rank is a Commander-interest proxy, not sales demand. No inventory, verified per-printing transaction counts, or executable bid depth is included; dip and spike lanes are watchlists only, and news matches are leads, not proof of causation.",
        "research_articles": articles[:8],
        "research_status": (
            f"{min(len(articles), 8)} recent articles · exact-name market-universe matching"
            if articles else " · ".join(research.get("feed_errors", [])) or "No recent research articles were returned."
        ),
        "opportunity_groups": {"upside": selected_upside, "downside": selected_downside, "commander_synergy": commander_synergy_candidates, "breakout": selected_breakouts, "breakout_provisional": selected_provisional, "premium_collector": selected_premium, **trade_watchlists},
        "signals": selected,
        "market_movers": market_movers,
    }


def _scryfall_search_total(response: httpx.Response) -> int:
    """Scryfall returns 404 when a search has zero matches; treat that as a valid zero."""
    if response.status_code == 404:
        return 0
    response.raise_for_status()
    return int(response.json().get("total_cards") or 0)


@router.post("/supply/collect", dependencies=[Depends(require_ingestion_token)])
async def collect_candidate_supply_metrics(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Refresh bounded Scryfall printing counts for today's highest-impact candidates."""
    payload = build_market_signals_payload(db, limit=15, days=90)
    candidate_ids = list(dict.fromkeys(
        str(item["printing_id"]) for item in payload["signals"] if item.get("printing_id")
    ))
    if not candidate_ids:
        return {"status": "no_candidates", "candidate_printings": 0, "oracle_cards_checked": 0}

    # Fill missing Oracle/printing identity for the small candidate set only.
    known_profiles = set(db.scalars(
        select(CardPrintingProfile.scryfall_id).where(CardPrintingProfile.scryfall_id.in_(candidate_ids))
    ).all())
    missing = [printing_id for printing_id in candidate_ids if printing_id not in known_profiles]
    errors: list[str] = []
    headers = {"User-Agent": "Vectra-Optima-Market-Intelligence/1.0", "Accept": "application/json"}
    async with httpx.AsyncClient(timeout=20, headers=headers) as client:
        for printing_id in missing:
            try:
                response = await client.get(f"https://api.scryfall.com/cards/{printing_id}")
                response.raise_for_status()
                upsert_scryfall_metadata(db, response.json())
            except Exception as exc:
                errors.append(f"printing {printing_id}: {str(exc)[:140]}")
            await asyncio.sleep(0.1)
        db.flush()

        oracle_ids = list(dict.fromkeys(db.scalars(
            select(CardPrintingProfile.oracle_id)
            .where(CardPrintingProfile.scryfall_id.in_(candidate_ids), CardPrintingProfile.oracle_id.is_not(None))
        ).all()))
        cutoff = (utc_now().date() - timedelta(days=365)).isoformat()
        checked = 0
        for oracle_id in oracle_ids:
            try:
                all_response = await client.get(
                    SCRYFALL_SEARCH_URL,
                    params={"q": f"oracleid:{oracle_id}", "unique": "prints", "order": "released", "dir": "desc"},
                )
                total_printings = _scryfall_search_total(all_response)
                await asyncio.sleep(0.1)

                recent_response = await client.get(
                    SCRYFALL_SEARCH_URL,
                    params={"q": f"oracleid:{oracle_id} released>={cutoff}", "unique": "prints"},
                )
                recent_printings = _scryfall_search_total(recent_response)

                profile = db.get(CardOracleProfile, oracle_id)
                if profile is None:
                    errors.append(f"oracle {oracle_id}: profile missing after printing metadata sync")
                    continue
                profile.printings_count = total_printings
                profile.recent_printings_365d = recent_printings
                profile.supply_checked_at = utc_now()
                checked += 1
            except Exception as exc:
                errors.append(f"oracle {oracle_id}: {str(exc)[:140]}")
            await asyncio.sleep(0.1)
    db.commit()
    return {
        "status": "partial" if errors else "completed",
        "candidate_printings": len(candidate_ids),
        "oracle_cards_checked": checked,
        "supply_window_days": 365,
        "errors": errors[:20],
        "note": "Printing counts are distinct Scryfall card printings, not print-run or copies-in-circulation counts. EDHREC rank is a Commander popularity proxy, not transaction demand.",
    }


@router.get("/signals")
def get_market_signals(
    limit: int = Query(default=15, ge=1, le=15),
    days: int = Query(default=90, ge=7, le=365),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return build_market_signals_payload(db, limit=limit, days=days)


@router.post("/forecasts/snapshot", dependencies=[Depends(require_ingestion_token)])
def snapshot_market_forecasts(
    db: Session = Depends(get_db),
    rebuild_empty: bool = False,
    append_missing: bool = False,
) -> dict[str, Any]:
    """Persist a daily snapshot; append only new candidates and never overwrite saved forecasts."""
    generated_at = utc_now()
    snapshot_date = generated_at.date()
    existing = db.scalar(
        select(ForecastSnapshotRun).where(
            ForecastSnapshotRun.snapshot_date == snapshot_date,
            ForecastSnapshotRun.model_version == MARKET_FORECAST_MODEL_VERSION,
            ForecastSnapshotRun.horizon_days == 30,
        )
    )
    rebuilding_empty = False
    appending_missing = False
    existing_rows = 0
    existing_ids: set[str] = set()
    if existing is not None:
        existing_rows = int(db.scalar(
            select(func.count()).select_from(ForecastSnapshot).where(ForecastSnapshot.run_id == existing.id)
        ) or 0)
        existing_ids = set(db.scalars(
            select(ForecastSnapshot.scryfall_id).where(ForecastSnapshot.run_id == existing.id)
        ).all())
        rebuilding_empty = bool(rebuild_empty and existing.snapshot_count == 0 and existing_rows == 0)
        appending_missing = bool(append_missing and existing_rows == existing.snapshot_count)
        if not rebuilding_empty and not appending_missing:
            return {
                "status": "already_exists",
                "run_id": existing.id,
                "snapshot_date": existing.snapshot_date.isoformat(),
                "model_version": existing.model_version,
                "snapshots_saved": existing.snapshot_count,
                "tracked": existing.tracked_count,
                "forecast_ready": existing.forecast_ready_count,
            }

    payload = build_market_signals_payload(db, limit=15, days=90)
    candidate_forecasts = [item for item in payload["signals"] if item.get("status") == "forecast"]
    forecasts = [
        item for item in candidate_forecasts
        if not appending_missing or str(item.get("printing_id")) not in existing_ids
    ]
    mover_snapshots = collect_market_mover_snapshot_entries(payload.get("market_movers") or {})
    snapshot_items: list[dict[str, Any]] = []
    forecast_ids = {str(item.get("printing_id")) for item in forecasts}
    for item in forecasts:
        snapshot_item = dict(item)
        snapshot_item["snapshot_kind"] = "forecast"
        snapshot_item["market_mover_entries"] = mover_snapshots.get(str(item.get("printing_id")), {}).get("entries", [])
        snapshot_items.append(snapshot_item)
    for printing_id, mover_record in mover_snapshots.items():
        if printing_id in forecast_ids or (appending_missing and printing_id in existing_ids):
            continue
        item = dict(mover_record["item"])
        if item.get("latest_price") is None or item.get("as_of") is None:
            continue
        item["projected_price"] = item.get("latest_price")
        item["projected_change_pct"] = 0.0
        item["price_only_projected_change_pct"] = None
        item["news_catalyst_score"] = None
        item["confidence_pct"] = 0
        item["signal"] = "market_mover"
        item["snapshot_kind"] = "market_mover"
        item["market_mover_entries"] = mover_record["entries"]
        snapshot_items.append(item)
    watermarks = []
    for item in snapshot_items:
        raw = item.get("input_watermark")
        if raw:
            try:
                parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
                watermarks.append(
                    parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
                )
            except (TypeError, ValueError, OverflowError):
                continue
    if existing is not None and existing.source_watermark is not None:
        watermarks.append(existing.source_watermark)
    source_watermark = max(watermarks) if watermarks else None

    if existing is None:
        run = ForecastSnapshotRun(
            snapshot_date=snapshot_date,
            model_version=MARKET_FORECAST_MODEL_VERSION,
            horizon_days=30,
            started_at=generated_at,
            finished_at=generated_at,
            status="completed",
            tracked_count=int(payload["tracked"]),
            forecast_ready_count=int(payload["forecast_ready"]),
            snapshot_count=len(snapshot_items),
            selection_policy="forecast_shortlist_plus_7_30_90d_market_movers",
            source_watermark=source_watermark,
        )
        db.add(run)
    else:
        run = existing
        run.started_at = generated_at
        run.finished_at = generated_at
        run.status = "completed"
        run.tracked_count = int(payload["tracked"])
        run.forecast_ready_count = int(payload["forecast_ready"])
        run.snapshot_count = existing_rows + len(snapshot_items)
        run.selection_policy = "forecast_shortlist_plus_7_30_90d_market_movers"
        run.source_watermark = source_watermark
    try:
        db.flush()
        for item in snapshot_items:
            raw_watermark = item.get("input_watermark")
            input_watermark = None
            if raw_watermark:
                try:
                    input_watermark = datetime.fromisoformat(str(raw_watermark).replace("Z", "+00:00"))
                    if input_watermark.tzinfo is None:
                        input_watermark = input_watermark.replace(tzinfo=timezone.utc)
                    else:
                        input_watermark = input_watermark.astimezone(timezone.utc)
                except (TypeError, ValueError, OverflowError):
                    input_watermark = None

            feature_snapshot = {
                key: item.get(key)
                for key in (
                    "as_of", "price_finish", "input_watermark", "latest_price",
                    "change_7d_pct", "change_30d_pct", "change_90d_pct",
                    "price_high_90d", "price_low_90d", "drawdown_from_90d_high_pct",
                    "range_position_90d_pct", "range_observations_90d", "price_range_90d_status",
                    "volatility_pct",
                    "observations", "history_days", "price_only_projected_change_pct",
                    "news_catalyst_score", "news_adjusted_projected_change_pct",
                    "confidence_pct", "signal", "opportunity_direction", "dip_type", "dip_explanation",
                    "impact_score", "oracle_id", "edhrec_rank", "printings_count",
                    "recent_printings_365d", "supply_checked_at", "supply_data_fresh", "printing_count_tier",
                    "recent_printings_share_pct", "supply_demand_profile", "cultural_attention_score", "cultural_evidence_status", "cultural_evidence_count_30d", "cultural_source_count_30d", "cultural_mentions_7d", "cultural_engagement_7d", "cultural_acceleration_pct", "cultural_sentiment", "adoption_evidence_status", "adoption_snapshot_count", "adoption_deck_count", "adoption_sampled_decks", "adoption_sampled_commander_count", "adoption_sample_cohort_hash", "adoption_inclusion_pct", "adoption_change_7d_pct", "adoption_change_30d_pct", "adoption_change_30d_pp", "prediction_engine",
                )
            }
            feature_snapshot["snapshot_kind"] = item.get("snapshot_kind", "forecast")
            feature_snapshot["market_mover_entries"] = item.get("market_mover_entries", [])
            db.add(ForecastSnapshot(
                run_id=run.id,
                scryfall_id=str(item["printing_id"]),
                snapshot_at=generated_at,
                as_of=date.fromisoformat(str(item["as_of"])),
                price_finish=item.get("price_finish"),
                latest_price=Decimal(str(item["latest_price"])),
                projected_price=Decimal(str(item.get("projected_price") if item.get("projected_price") is not None else item["latest_price"])),
                projected_change_pct=Decimal(str(item.get("projected_change_pct") if item.get("projected_change_pct") is not None else 0)),
                price_only_projected_change_pct=(
                    Decimal(str(item["price_only_projected_change_pct"]))
                    if item.get("price_only_projected_change_pct") is not None else None
                ),
                news_catalyst_score=(
                    Decimal(str(item["news_catalyst_score"]))
                    if item.get("news_catalyst_score") is not None else None
                ),
                confidence_pct=int(item["confidence_pct"]),
                signal=str(item.get("signal") or "neutral"),
                input_watermark=input_watermark,
                feature_snapshot=feature_snapshot,
                forecast_payload=item,
            ))
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(
            select(ForecastSnapshotRun).where(
                ForecastSnapshotRun.snapshot_date == snapshot_date,
                ForecastSnapshotRun.model_version == MARKET_FORECAST_MODEL_VERSION,
                ForecastSnapshotRun.horizon_days == 30,
            )
        )
        if existing is not None:
            return {
                "status": "already_exists",
                "run_id": existing.id,
                "snapshot_date": existing.snapshot_date.isoformat(),
                "model_version": existing.model_version,
                "snapshots_saved": existing.snapshot_count,
                "tracked": existing.tracked_count,
                "forecast_ready": existing.forecast_ready_count,
            }
        raise
    except Exception:
        db.rollback()
        raise

    result_status = (
        "rebuilt_empty" if rebuilding_empty
        else "appended" if appending_missing and forecasts
        else "no_new_candidates" if appending_missing
        else "created"
    )
    return {
        "status": result_status,
        "run_id": run.id,
        "snapshot_date": snapshot_date.isoformat(),
        "model_version": MARKET_FORECAST_MODEL_VERSION,
        "horizon_days": 30,
        "tracked": int(payload["tracked"]),
        "forecast_ready": int(payload["forecast_ready"]),
        "snapshots_saved": run.snapshot_count,
        "snapshots_added": len(snapshot_items),
        "forecast_snapshots_added": len(forecasts),
        "market_mover_printings_added": sum(1 for item in snapshot_items if item.get("market_mover_entries")),
        "selection_policy": run.selection_policy,
        "source_watermark": source_watermark.isoformat() if source_watermark else None,
    }



@router.get("/forecasts/snapshots/evaluation")
def get_forecast_snapshot_evaluation(
    limit_runs: int = Query(default=40, ge=1, le=90),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Evaluate matured daily shortlist snapshots against the same saved finish."""
    today = utc_now().date()
    # Current snapshots use a 30-day horizon. Restrict the run lookup before
    # loading price histories so recent, not-yet-matured rows do not dominate.
    runs = list(db.scalars(
        select(ForecastSnapshotRun)
        .where(ForecastSnapshotRun.snapshot_date <= today - timedelta(days=30))
        .order_by(ForecastSnapshotRun.snapshot_date.desc())
        .limit(limit_runs)
    ).all())
    if not runs:
        return {
            "status": "warming_up",
            "model_version": MARKET_FORECAST_MODEL_VERSION,
            "matured_runs": 0,
            "snapshots_considered": 0,
            "evaluated": 0,
            "awaiting_price_observation": 0,
            "groups": [],
            "note": "Forecast snapshots need to age through their 30-day horizon before live outcome evaluation is possible.",
        }

    run_by_id = {run.id: run for run in runs}
    snapshots = list(db.scalars(
        select(ForecastSnapshot)
        .where(ForecastSnapshot.run_id.in_(list(run_by_id)))
        .order_by(ForecastSnapshot.snapshot_at.desc())
    ).all())
    # Market-mover-only rows share the immutable snapshot table but are not
    # forecasts; keep them out of prediction-error and directional-accuracy stats.
    forecast_snapshots = [
        snapshot for snapshot in snapshots
        if (snapshot.feature_snapshot or {}).get("snapshot_kind") != "market_mover"
    ]
    eligible = [
        snapshot for snapshot in forecast_snapshots
        if today >= snapshot.as_of + timedelta(days=run_by_id[snapshot.run_id].horizon_days)
    ]
    if not eligible:
        return {
            "status": "warming_up",
            "model_version": MARKET_FORECAST_MODEL_VERSION,
            "matured_runs": len(runs),
            "snapshots_considered": len(forecast_snapshots),
            "evaluated": 0,
            "awaiting_price_observation": 0,
            "groups": [],
            "note": "No snapshots have reached their forecast horizon yet.",
        }

    target_dates = [
        snapshot.as_of + timedelta(days=run_by_id[snapshot.run_id].horizon_days)
        for snapshot in eligible
    ]
    histories = load_price_history_by_printing(
        db,
        list({snapshot.scryfall_id for snapshot in eligible}),
        min(target_dates),
    )
    finish_fields = {"normal": "market_usd", "foil": "foil_usd", "etched": "etched_usd"}
    grouped: dict[tuple[str, int], dict[str, Any]] = {}
    awaiting_total = 0

    for snapshot in eligible:
        run = run_by_id[snapshot.run_id]
        key = (run.model_version, run.horizon_days)
        group = grouped.setdefault(key, {
            "model_version": run.model_version,
            "horizon_days": run.horizon_days,
            "run_count": 0,
            "snapshot_count": 0,
            "evaluated": 0,
            "awaiting_price_observation": 0,
            "final_errors": [],
            "price_only_errors": [],
            "zero_change_errors": [],
            "momentum_errors": [],
            "momentum_final_errors": [],
            "direction_correct": 0,
            "news_overlay_lifts": [],
            "downside_classifications": {},
            "ranked_candidates": {},
        })
        group["snapshot_count"] += 1

        feature_snapshot = snapshot.feature_snapshot or {}
        snapshot_direction = feature_snapshot.get("opportunity_direction")
        if snapshot_direction is None:
            snapshot_direction = "downside" if float(snapshot.projected_change_pct) < 0 else "upside"
        classification_group = None
        if snapshot_direction == "downside":
            dip_type = str(feature_snapshot.get("dip_type") or "unclassified_downside")
            classification_group = group["downside_classifications"].setdefault(dip_type, {
                "snapshot_count": 0,
                "evaluated": 0,
                "awaiting_price_observation": 0,
                "actual_changes": [],
                "absolute_errors": [],
                "rebounded": 0,
                "continued_decline": 0,
                "flat": 0,
                "90_day_evaluated": 0,
                "90_day_awaiting_maturity": 0,
                "90_day_awaiting_price_observation": 0,
                "90_day_actual_changes": [],
                "90_day_rebounded": 0,
                "90_day_continued_decline": 0,
                "90_day_flat": 0,
            })
            classification_group["snapshot_count"] += 1

        field = finish_fields.get(snapshot.price_finish)
        try:
            baseline_price = float(snapshot.latest_price) if snapshot.latest_price is not None else None
            baseline_valid = baseline_price is not None and math.isfinite(baseline_price) and baseline_price > 0
        except (TypeError, ValueError, OverflowError):
            baseline_price = None
            baseline_valid = False

        def find_target_price(target: date) -> float | None:
            if field is None or not baseline_valid:
                return None
            last_allowed = target + timedelta(days=7)
            for history_row in histories.get(snapshot.scryfall_id, []):
                if history_row.observed_on < target or history_row.observed_on > last_allowed:
                    continue
                raw_value = getattr(history_row, field, None)
                try:
                    candidate = float(raw_value) if raw_value is not None else None
                except (TypeError, ValueError, OverflowError):
                    continue
                if candidate is not None and math.isfinite(candidate) and candidate > 0:
                    return candidate
            return None

        target_date = snapshot.as_of + timedelta(days=run.horizon_days)
        actual_price = find_target_price(target_date)
        if actual_price is None:
            group["awaiting_price_observation"] += 1
            awaiting_total += 1
            if classification_group is not None:
                classification_group["awaiting_price_observation"] += 1
        else:
            actual_change = (actual_price / baseline_price - 1.0) * 100.0
            final_forecast = float(snapshot.projected_change_pct)
            price_only_forecast = (
                float(snapshot.price_only_projected_change_pct)
                if snapshot.price_only_projected_change_pct is not None
                else final_forecast
            )
            final_error = abs(final_forecast - actual_change)
            price_only_error = abs(price_only_forecast - actual_change)
            zero_error = abs(actual_change)
            raw_change_7d = (snapshot.feature_snapshot or {}).get("change_7d_pct")
            if raw_change_7d is not None:
                try:
                    momentum_forecast = float(raw_change_7d) * (run.horizon_days / 7.0)
                    if math.isfinite(momentum_forecast):
                        group["momentum_errors"].append(abs(momentum_forecast - actual_change))
                        group["momentum_final_errors"].append(final_error)
                except (TypeError, ValueError, OverflowError):
                    pass
            predicted_direction = 1 if final_forecast > 0 else -1 if final_forecast < 0 else 0
            actual_direction = 1 if actual_change > 0 else -1 if actual_change < 0 else 0

            group["evaluated"] += 1
            group["final_errors"].append(final_error)
            group["price_only_errors"].append(price_only_error)
            group["zero_change_errors"].append(zero_error)
            group["direction_correct"] += int(predicted_direction == actual_direction)
            group["news_overlay_lifts"].append(price_only_error - final_error)

            # Evaluate whether higher-ranked candidates actually deliver
            # larger moves and better directional outcomes, ranked within
            # each daily run and direction to control for market regime.
            raw_impact = feature_snapshot.get("impact_score")
            try:
                impact_score = float(raw_impact) if raw_impact is not None else (
                    abs(final_forecast) * float(snapshot.confidence_pct or 0) / 100.0
                )
            except (TypeError, ValueError, OverflowError):
                impact_score = 0.0
            if not math.isfinite(impact_score):
                impact_score = 0.0
            rank_key = (snapshot.run_id, snapshot_direction)
            group["ranked_candidates"].setdefault(rank_key, []).append({
                "impact_score": impact_score,
                "actual_change": actual_change,
                "absolute_actual_change": abs(actual_change),
                "absolute_error": final_error,
                "direction_correct": predicted_direction == actual_direction,
            })

            if classification_group is not None:
                classification_group["evaluated"] += 1
                classification_group["actual_changes"].append(actual_change)
                classification_group["absolute_errors"].append(final_error)
                if actual_change > 0:
                    classification_group["rebounded"] += 1
                elif actual_change < 0:
                    classification_group["continued_decline"] += 1
                else:
                    classification_group["flat"] += 1

        if classification_group is not None:
            long_target = snapshot.as_of + timedelta(days=90)
            if today < long_target:
                classification_group["90_day_awaiting_maturity"] += 1
            else:
                long_price = find_target_price(long_target)
                if long_price is None:
                    classification_group["90_day_awaiting_price_observation"] += 1
                else:
                    long_change = (long_price / baseline_price - 1.0) * 100.0
                    classification_group["90_day_evaluated"] += 1
                    classification_group["90_day_actual_changes"].append(long_change)
                    if long_change > 0:
                        classification_group["90_day_rebounded"] += 1
                    elif long_change < 0:
                        classification_group["90_day_continued_decline"] += 1
                    else:
                        classification_group["90_day_flat"] += 1

    results = []
    evaluated_total = 0
    for group in grouped.values():
        n = group["evaluated"]
        evaluated_total += n
        rank_bands: dict[tuple[str, str], dict[str, Any]] = {}
        for (_run_id, direction), candidates in group["ranked_candidates"].items():
            ranked = sorted(candidates, key=lambda item: item["impact_score"], reverse=True)
            for position, candidate in enumerate(ranked, start=1):
                band = "1-5" if position <= 5 else "6-10" if position <= 10 else "11-15"
                aggregate = rank_bands.setdefault((direction, band), {
                    "count": 0, "actual_changes": [], "absolute_moves": [],
                    "absolute_errors": [], "direction_correct": 0,
                })
                aggregate["count"] += 1
                aggregate["actual_changes"].append(candidate["actual_change"])
                aggregate["absolute_moves"].append(candidate["absolute_actual_change"])
                aggregate["absolute_errors"].append(candidate["absolute_error"])
                aggregate["direction_correct"] += int(candidate["direction_correct"])
        rank_outcomes = [
            {
                "direction": direction,
                "rank_band": band,
                "candidate_count": values["count"],
                "mean_actual_change_pct": round(mean(values["actual_changes"]), 3),
                "mean_absolute_actual_move_pct": round(mean(values["absolute_moves"]), 3),
                "mean_absolute_error_pct": round(mean(values["absolute_errors"]), 3),
                "directional_accuracy_pct": round(values["direction_correct"] / values["count"] * 100, 1),
            }
            for (direction, band), values in sorted(rank_bands.items())
        ]
        results.append({
            "model_version": group["model_version"],
            "horizon_days": group["horizon_days"],
            "run_count": len({
                snapshot.run_id for snapshot in eligible
                if (run_by_id[snapshot.run_id].model_version, run_by_id[snapshot.run_id].horizon_days)
                == (group["model_version"], group["horizon_days"])
            }),
            "snapshot_count": group["snapshot_count"],
            "evaluated": n,
            "awaiting_price_observation": group["awaiting_price_observation"],
            "mean_absolute_error_pct": round(mean(group["final_errors"]), 3) if n else None,
            "price_only_mean_absolute_error_pct": round(mean(group["price_only_errors"]), 3) if n else None,
            "zero_change_baseline_mae_pct": round(mean(group["zero_change_errors"]), 3) if n else None,
            "model_vs_zero_change_mae_lift_pct": round(
                mean(group["zero_change_errors"]) - mean(group["final_errors"]), 3
            ) if n else None,
            "momentum_sample_count": len(group["momentum_errors"]),
            "momentum_baseline_mae_pct": round(mean(group["momentum_errors"]), 3) if group["momentum_errors"] else None,
            "model_vs_momentum_mae_lift_pct": round(
                mean(group["momentum_errors"]) - mean(group["momentum_final_errors"]), 3
            ) if group["momentum_errors"] else None,
            "price_only_vs_zero_change_mae_lift_pct": round(
                mean(group["zero_change_errors"]) - mean(group["price_only_errors"]), 3
            ) if n else None,
            "directional_accuracy_pct": round(group["direction_correct"] / n * 100, 1) if n else None,
            "news_overlay_mae_lift_pct": round(mean(group["news_overlay_lifts"]), 3) if n else None,
            "candidate_rank_outcomes": rank_outcomes,
            "candidate_rank_method": "Ranked by saved impact_score within each daily run and direction; bands 1-5, 6-10, and 11-15 are descriptive and require adequate samples.",
            "downside_classification_outcomes": [
                {
                    "dip_type": dip_type,
                    "snapshot_count": outcome["snapshot_count"],
                    "evaluated": outcome["evaluated"],
                    "awaiting_price_observation": outcome["awaiting_price_observation"],
                    "mean_actual_change_pct": round(mean(outcome["actual_changes"]), 3) if outcome["evaluated"] else None,
                    "median_actual_change_pct": round(median(outcome["actual_changes"]), 3) if outcome["evaluated"] else None,
                    "mean_absolute_error_pct": round(mean(outcome["absolute_errors"]), 3) if outcome["evaluated"] else None,
                    "30_day_rebound_rate_pct": round(outcome["rebounded"] / outcome["evaluated"] * 100, 1) if outcome["evaluated"] else None,
                    "30_day_continued_decline_rate_pct": round(outcome["continued_decline"] / outcome["evaluated"] * 100, 1) if outcome["evaluated"] else None,
                    "30_day_flat_rate_pct": round(outcome["flat"] / outcome["evaluated"] * 100, 1) if outcome["evaluated"] else None,
                    "90_day_evaluated": outcome["90_day_evaluated"],
                    "90_day_awaiting_maturity": outcome["90_day_awaiting_maturity"],
                    "90_day_awaiting_price_observation": outcome["90_day_awaiting_price_observation"],
                    "90_day_mean_actual_change_pct": round(mean(outcome["90_day_actual_changes"]), 3) if outcome["90_day_evaluated"] else None,
                    "90_day_median_actual_change_pct": round(median(outcome["90_day_actual_changes"]), 3) if outcome["90_day_evaluated"] else None,
                    "90_day_rebound_rate_pct": round(outcome["90_day_rebounded"] / outcome["90_day_evaluated"] * 100, 1) if outcome["90_day_evaluated"] else None,
                    "90_day_continued_decline_rate_pct": round(outcome["90_day_continued_decline"] / outcome["90_day_evaluated"] * 100, 1) if outcome["90_day_evaluated"] else None,
                    "90_day_flat_rate_pct": round(outcome["90_day_flat"] / outcome["90_day_evaluated"] * 100, 1) if outcome["90_day_evaluated"] else None,
                }
                for dip_type, outcome in sorted(group["downside_classifications"].items())
            ],
        })

    results.sort(key=lambda item: (item["model_version"], item["horizon_days"]))
    return {
        "status": "evaluated" if evaluated_total else "awaiting_outcomes",
        "matured_runs": len(runs),
        "snapshots_considered": len(eligible),
        "evaluated": evaluated_total,
        "awaiting_price_observation": awaiting_total,
        "outcome_grace_days": 7,
        "groups": results,
        "note": "Evaluation uses each snapshot's original finish and the first usable price observation on or within seven days after each target date. 30-day and 90-day downside follow-through are measured against the original snapshot price; positive return means rebound and negative return means continued decline. The 90-day figures are realized outcomes, not a 90-day forecast. These are descriptive rates, not proof of causation or investment probabilities, and require adequate sample counts. Positive news_overlay_mae_lift_pct means the news adjustment reduced absolute error. This top-shortlist sample is not a universe-wide accuracy estimate.",
    }


@router.get("/movers/evaluation")
def get_market_mover_snapshot_evaluation(
    limit_runs: int = Query(default=90, ge=1, le=180),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Measure whether daily Market Movers continue in their original direction."""
    today = utc_now().date()
    runs = list(db.scalars(
        select(ForecastSnapshotRun)
        .where(ForecastSnapshotRun.snapshot_date <= today - timedelta(days=7))
        .order_by(ForecastSnapshotRun.snapshot_date.desc())
        .limit(limit_runs)
    ).all())
    if not runs:
        return {
            "status": "warming_up",
            "matured_runs": 0,
            "snapshot_printings": 0,
            "candidate_observations": 0,
            "evaluated": 0,
            "awaiting_maturity": 0,
            "awaiting_price_observation": 0,
            "groups": [],
            "note": "Market-mover snapshots need to age through their 7-, 30-, or 90-day forward window before follow-through can be measured.",
        }

    run_by_id = {run.id: run for run in runs}
    snapshots = list(db.scalars(
        select(ForecastSnapshot)
        .where(ForecastSnapshot.run_id.in_(list(run_by_id)))
        .order_by(ForecastSnapshot.snapshot_at.desc())
    ).all())
    mover_snapshots = [
        snapshot for snapshot in snapshots
        if (snapshot.feature_snapshot or {}).get("market_mover_entries")
    ]
    entries_total = sum(
        len((snapshot.feature_snapshot or {}).get("market_mover_entries") or [])
        for snapshot in mover_snapshots
    )
    if not mover_snapshots:
        return {
            "status": "warming_up",
            "matured_runs": len(runs),
            "snapshot_printings": 0,
            "candidate_observations": 0,
            "evaluated": 0,
            "awaiting_maturity": 0,
            "awaiting_price_observation": 0,
            "groups": [],
            "note": "No daily Market Movers have been captured yet. The next daily forecast snapshot will begin the forward test.",
        }

    finish_fields = {"normal": "market_usd", "foil": "foil_usd", "etched": "etched_usd"}
    eligible_targets: list[date] = []
    printing_ids: set[str] = set()
    for snapshot in mover_snapshots:
        for entry in (snapshot.feature_snapshot or {}).get("market_mover_entries") or []:
            try:
                period_days = int(entry.get("period_days") or 0)
            except (TypeError, ValueError):
                continue
            if period_days not in (7, 30, 90):
                continue
            target = snapshot.as_of + timedelta(days=period_days)
            if today >= target:
                eligible_targets.append(target)
                printing_ids.add(snapshot.scryfall_id)

    histories = load_price_history_by_printing(
        db,
        list(printing_ids),
        min(eligible_targets) if eligible_targets else today,
    ) if printing_ids else {}

    grouped: dict[tuple[int, str, str], dict[str, Any]] = {}
    awaiting_maturity = 0
    awaiting_price_observation = 0
    evaluated_total = 0

    for snapshot in mover_snapshots:
        feature_snapshot = snapshot.feature_snapshot or {}
        entries = feature_snapshot.get("market_mover_entries") or []
        try:
            baseline_price = float(snapshot.latest_price)
            baseline_valid = math.isfinite(baseline_price) and baseline_price > 0
        except (TypeError, ValueError, OverflowError):
            baseline_price = None
            baseline_valid = False
        field = finish_fields.get(snapshot.price_finish)

        for entry in entries:
            try:
                period_days = int(entry.get("period_days") or 0)
                rank = int(entry.get("rank") or 0)
            except (TypeError, ValueError):
                continue
            segment = str(entry.get("segment") or "ordinary")
            direction = str(entry.get("direction") or "")
            if period_days not in (7, 30, 90) or direction not in ("gainers", "losers") or rank < 1:
                continue
            key = (period_days, segment, direction)
            group = grouped.setdefault(key, {
                "period_days": period_days,
                "segment": segment,
                "direction": direction,
                "snapshot_count": 0,
                "evaluated": 0,
                "awaiting_maturity": 0,
                "awaiting_price_observation": 0,
                "actual_changes": [],
                "follow_through": 0,
                "rank_bands": {},
            })
            group["snapshot_count"] += 1
            target_date = snapshot.as_of + timedelta(days=period_days)
            if today < target_date:
                group["awaiting_maturity"] += 1
                awaiting_maturity += 1
                continue
            if not baseline_valid or field is None:
                group["awaiting_price_observation"] += 1
                awaiting_price_observation += 1
                continue

            actual_price = None
            last_allowed = target_date + timedelta(days=7)
            for history_row in histories.get(snapshot.scryfall_id, []):
                if history_row.observed_on < target_date or history_row.observed_on > last_allowed:
                    continue
                raw_value = getattr(history_row, field, None)
                try:
                    candidate_price = float(raw_value) if raw_value is not None else None
                except (TypeError, ValueError, OverflowError):
                    continue
                if candidate_price is not None and math.isfinite(candidate_price) and candidate_price > 0:
                    actual_price = candidate_price
                    break

            if actual_price is None:
                group["awaiting_price_observation"] += 1
                awaiting_price_observation += 1
                continue

            actual_change = (actual_price / baseline_price - 1.0) * 100.0
            continued = market_mover_follow_through(direction, actual_change)
            group["evaluated"] += 1
            group["actual_changes"].append(actual_change)
            group["follow_through"] += int(continued)
            evaluated_total += 1

            band = "1-5" if rank <= 5 else "6-10" if rank <= 10 else "11-15"
            rank_group = group["rank_bands"].setdefault(band, {
                "candidate_count": 0,
                "actual_changes": [],
                "follow_through": 0,
            })
            rank_group["candidate_count"] += 1
            rank_group["actual_changes"].append(actual_change)
            rank_group["follow_through"] += int(continued)

    results = []
    for key, group in sorted(grouped.items()):
        n = group["evaluated"]
        rank_outcomes = []
        for band, values in sorted(group["rank_bands"].items()):
            count = values["candidate_count"]
            rank_outcomes.append({
                "rank_band": band,
                "candidate_count": count,
                "mean_actual_change_pct": round(mean(values["actual_changes"]), 3),
                "follow_through_rate_pct": round(values["follow_through"] / count * 100, 1),
            })
        results.append({
            "period_days": group["period_days"],
            "segment": group["segment"],
            "direction": group["direction"],
            "snapshot_count": group["snapshot_count"],
            "evaluated": n,
            "awaiting_maturity": group["awaiting_maturity"],
            "awaiting_price_observation": group["awaiting_price_observation"],
            "mean_actual_change_pct": round(mean(group["actual_changes"]), 3) if n else None,
            "median_actual_change_pct": round(median(group["actual_changes"]), 3) if n else None,
            "follow_through_rate_pct": round(group["follow_through"] / n * 100, 1) if n else None,
            "rank_outcomes": rank_outcomes,
        })

    return {
        "status": "evaluated" if evaluated_total else "awaiting_outcomes",
        "matured_runs": len(runs),
        "snapshot_printings": len(mover_snapshots),
        "candidate_observations": entries_total,
        "evaluated": evaluated_total,
        "awaiting_maturity": awaiting_maturity,
        "awaiting_price_observation": awaiting_price_observation,
        "outcome_grace_days": 7,
        "groups": results,
        "note": "Each daily Market Movers entry is compared with the first usable same-finish price observation on or within seven days after its own 7-, 30-, or 90-day forward target. Follow-through means a gainer remains positive or a loser remains negative versus the snapshot price. These are realized historical continuation rates, not investment probabilities, executable returns, or proof of liquidity.",
    }
