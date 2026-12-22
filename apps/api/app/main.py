import asyncio
import logging
import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select

from app.database import get_session_factory, initialize_database
from app.market import ingest_daily_prices, router as market_router
from app.models import IngestionRun
from app.cardbase import router as cardbase_router
from app.competitive import router as competitive_router
from app.card_intelligence import router as card_intelligence_router
from app.market_drivers import router as market_drivers_router
from app.youtube_signals import router as youtube_signals_router
from app.x_signals import router as x_signals_router
from app.evidence_coverage import router as evidence_coverage_router

logger = logging.getLogger("merx.scheduler")
EASTERN = ZoneInfo("America/New_York")
DAILY_INGESTION_HOUR = 15
DAILY_INGESTION_MINUTE = 17
_daily_ingestion_lock = asyncio.Lock()
_daily_scheduler_task: asyncio.Task | None = None


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def should_run_daily_ingestion(latest_run: IngestionRun | None, now: datetime) -> bool:
    """Run once daily at 3:17 p.m. America/New_York, with stale-run recovery."""
    current_utc = _as_utc(now)
    current_eastern = current_utc.astimezone(EASTERN)
    if (current_eastern.hour, current_eastern.minute) < (DAILY_INGESTION_HOUR, DAILY_INGESTION_MINUTE):
        return False
    if latest_run is None:
        return True

    started_at = _as_utc(latest_run.started_at)
    if started_at.astimezone(EASTERN).date() != current_eastern.date():
        return True
    if latest_run.status == "completed":
        return False
    if latest_run.status == "running":
        return (current_utc - started_at).total_seconds() > 20 * 60
    if latest_run.status == "failed":
        finished_at = _as_utc(latest_run.finished_at or latest_run.started_at)
        return (current_utc - finished_at).total_seconds() > 15 * 60
    return False


async def _daily_market_ingestion_scheduler() -> None:
    """Keep daily Scryfall/TCGCSV snapshots current without a separate cron service."""
    await asyncio.sleep(15)
    while True:
        try:
            if not _daily_ingestion_lock.locked():
                factory = get_session_factory()
                with factory() as db:
                    latest = db.scalar(
                        select(IngestionRun).order_by(IngestionRun.started_at.desc()).limit(1)
                    )
                    if should_run_daily_ingestion(latest, datetime.now(timezone.utc)):
                        async with _daily_ingestion_lock:
                            result = await ingest_daily_prices(db)
                            logger.info("Daily market ingestion completed: %s", result)
        except Exception:
            logger.exception("Daily market ingestion scheduler encountered an error.")
        await asyncio.sleep(60)


origins = [origin.strip() for origin in os.getenv("VECTRA_WEB_ORIGIN", "http://localhost:3000").split(",") if origin.strip()]
app = FastAPI(
    title="Vectra Optima API",
    version="0.2.0",
    description="Market intelligence for collectibles, beginning with Magic: The Gathering.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Accept", "X-Vectra-Token"],
)

app.include_router(market_router)
app.include_router(cardbase_router)
app.include_router(competitive_router)
app.include_router(card_intelligence_router)
app.include_router(market_drivers_router)
app.include_router(youtube_signals_router)
app.include_router(x_signals_router)
app.include_router(evidence_coverage_router)


@app.on_event("startup")
async def startup() -> None:
    global _daily_scheduler_task
    initialize_database()
    if _daily_scheduler_task is None or _daily_scheduler_task.done():
        _daily_scheduler_task = asyncio.create_task(_daily_market_ingestion_scheduler())


@app.get("/health", tags=["operations"])
async def health() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "vectra-api",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/api/v1", tags=["meta"])
async def api_root() -> dict[str, str]:
    return {
        "name": "Vectra Optima",
        "version": "0.2.0",
        "market": "Magic: The Gathering",
        "status": "market-history",
    }
