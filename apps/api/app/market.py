import asyncio
import os
import secrets
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import IngestionRun, PriceObservation, TrackedPrinting, utc_now
from app.signals import evaluate_price_series

router = APIRouter(prefix="/api/v1/market", tags=["market data"])
SCRYFALL_COLLECTION_URL = "https://api.scryfall.com/cards/collection"


class TrackPrinting(BaseModel):
    id: UUID
    name: str = Field(min_length=1, max_length=300)
    set_code: str | None = Field(default=None, max_length=20)
    collector_number: str | None = Field(default=None, max_length=40)


class TrackRequest(BaseModel):
    printings: list[TrackPrinting] = Field(min_length=1, max_length=500)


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
            row.last_seen_at = now
    db.commit()
    return {"received": len(payload.printings), "newly_tracked": added}


@router.post("/ingest/daily", dependencies=[Depends(require_ingestion_token)])
async def ingest_daily_prices(db: Session = Depends(get_db)) -> dict[str, Any]:
    started = utc_now()
    run = IngestionRun(started_at=started, status="running")
    db.add(run)
    db.commit()
    db.refresh(run)

    tracked = list(db.scalars(select(TrackedPrinting).where(TrackedPrinting.active.is_(True))).all())
    run.tracked_count = len(tracked)
    db.commit()
    if not tracked:
        run.status = "completed"
        run.finished_at = utc_now()
        db.commit()
        return {"status": "completed", "tracked": 0, "updated": 0, "missing_prices": 0}

    updated = 0
    missing = 0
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
                    prices = card.get("prices") or {}
                    market = decimal_price(prices.get("usd"))
                    foil = decimal_price(prices.get("usd_foil"))
                    etched = decimal_price(prices.get("usd_etched"))
                    if market is None and foil is None and etched is None:
                        missing += 1
                        continue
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
                    updated += 1
                db.commit()
                if offset + 75 < len(tracked):
                    await asyncio.sleep(0.12)

        run.status = "completed"
        run.updated_count = updated
        run.missing_price_count = missing
        run.finished_at = utc_now()
        db.commit()
        return {"status": "completed", "tracked": len(tracked), "updated": updated, "missing_prices": missing, "observed_on": today.isoformat()}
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
    points = list(db.scalars(
        select(PriceObservation)
        .where(PriceObservation.scryfall_id == key, PriceObservation.observed_on >= cutoff)
        .order_by(PriceObservation.observed_on.asc())
    ).all())
    return {
        "printing": {"id": key, "name": printing.name, "set_code": printing.set_code, "collector_number": printing.collector_number},
        "provider": "Scryfall",
        "price_source": "TCGplayer-reported market prices",
        "currency": "USD",
        "points": [{
            "date": point.observed_on.isoformat(),
            "captured_at": point.captured_at.isoformat(),
            "market": float(point.market_usd) if point.market_usd is not None else None,
            "foil": float(point.foil_usd) if point.foil_usd is not None else None,
            "etched": float(point.etched_usd) if point.etched_usd is not None else None,
        } for point in points],
    }


@router.get("/signals")
def get_market_signals(
    limit: int = Query(default=50, ge=1, le=200),
    days: int = Query(default=90, ge=7, le=365),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cutoff = datetime.now(timezone.utc).date() - timedelta(days=days - 1)
    tracked = list(db.scalars(
        select(TrackedPrinting).where(TrackedPrinting.active.is_(True)).order_by(TrackedPrinting.last_seen_at.desc()).limit(500)
    ).all())
    signals = []
    for printing in tracked:
        observations = list(db.scalars(
            select(PriceObservation)
            .where(PriceObservation.scryfall_id == printing.scryfall_id, PriceObservation.observed_on >= cutoff)
            .order_by(PriceObservation.observed_on.asc())
        ).all())
        points = [{"date": row.observed_on, "price": float(row.market_usd) if row.market_usd is not None else None} for row in observations]
        signal = evaluate_price_series(printing.name, points, datetime.now(timezone.utc).date())
        signal["printing_id"] = printing.scryfall_id
        signal["set_code"] = printing.set_code
        signals.append(signal)
    forecasts = [item for item in signals if item.get("status") == "forecast"]
    forecasts.sort(key=lambda item: abs(item.get("projected_change_pct", 0)), reverse=True)
    return {
        "provider": "Scryfall",
        "price_source": "TCGplayer-reported market prices",
        "currency": "USD",
        "horizon_days": 30,
        "tracked": len(tracked),
        "forecast_ready": len(forecasts),
        "insufficient_data": len(signals) - len(forecasts),
        "methodology": "Momentum and trend agreement adjusted for realized volatility. Forecasts require at least 7 observations across 7 calendar days. No catalyst, inventory, sales-volume, or reprint data is included.",
        "signals": forecasts[:limit] + [item for item in signals if item.get("status") != "forecast"][:limit],
    }
