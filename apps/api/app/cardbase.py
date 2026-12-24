import asyncio
import os
import secrets
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from pydantic import BaseModel, Field

from app.database import get_db, get_session_factory
from app.market import build_market_signals_payload, require_ingestion_token
from app.models import CardbaseImportJob, CardbaseImportState, CardbaseWorkerLease, ExternalPriceObservation, PriceObservation, TrackedPrinting, utc_now

router = APIRouter(
    prefix="/api/v1/market/cardbase",
    tags=["Cardbase historical prices"],
)

CARDBASE_PRICE_URL = "https://api.cardbase.dev/v1/printings/{scryfall_id}/prices"
MAX_BATCH_SIZE = 25


class MTGJSONPricePoint(BaseModel):
    scryfall_id: str = Field(min_length=36, max_length=36)
    finish: Literal["normal", "foil", "etched"]
    observed_on: date
    price: Decimal = Field(gt=0)


class MTGJSONImportRequest(BaseModel):
    source_build_date: date
    points: list[MTGJSONPricePoint] = Field(min_length=1, max_length=10000)
REQUEST_INTERVAL_SECONDS = 1.1
MAX_CONCURRENT_REQUESTS = 5
WORKER_LEASE_NAME = "cardbase-import"
WORKER_LEASE_SECONDS = 300
_import_lock = asyncio.Lock()
_worker_scheduled = False
_watchdog_task: asyncio.Task | None = None


def _acquire_cardbase_worker_lease(
    db: Session,
    owner_token: str,
    job_id: int,
    now: datetime | None = None,
) -> bool:
    current = now or utc_now()
    expires = current + timedelta(seconds=WORKER_LEASE_SECONDS)
    lease = db.get(CardbaseWorkerLease, WORKER_LEASE_NAME)
    if lease is None:
        db.add(CardbaseWorkerLease(
            lease_name=WORKER_LEASE_NAME,
            owner_token=owner_token,
            job_id=job_id,
            expires_at=expires,
            heartbeat_at=current,
            updated_at=current,
        ))
        try:
            db.flush()
            return True
        except IntegrityError:
            db.rollback()
            return False

    result = db.execute(
        update(CardbaseWorkerLease)
        .where(
            CardbaseWorkerLease.lease_name == WORKER_LEASE_NAME,
            CardbaseWorkerLease.expires_at <= current,
        )
        .values(
            owner_token=owner_token,
            job_id=job_id,
            expires_at=expires,
            heartbeat_at=current,
            updated_at=current,
        )
        .execution_options(synchronize_session=False)
    )
    return result.rowcount == 1


def _heartbeat_cardbase_worker_lease(
    db: Session,
    owner_token: str,
    job_id: int,
    now: datetime | None = None,
) -> bool:
    current = now or utc_now()
    result = db.execute(
        update(CardbaseWorkerLease)
        .where(
            CardbaseWorkerLease.lease_name == WORKER_LEASE_NAME,
            CardbaseWorkerLease.owner_token == owner_token,
            CardbaseWorkerLease.job_id == job_id,
            CardbaseWorkerLease.expires_at > current,
        )
        .values(
            expires_at=current + timedelta(seconds=WORKER_LEASE_SECONDS),
            heartbeat_at=current,
            updated_at=current,
        )
        .execution_options(synchronize_session=False)
    )
    return result.rowcount == 1


def _release_cardbase_worker_lease(
    db: Session,
    owner_token: str,
    job_id: int,
    now: datetime | None = None,
) -> bool:
    current = now or utc_now()
    result = db.execute(
        update(CardbaseWorkerLease)
        .where(
            CardbaseWorkerLease.lease_name == WORKER_LEASE_NAME,
            CardbaseWorkerLease.owner_token == owner_token,
            CardbaseWorkerLease.job_id == job_id,
        )
        .values(
            owner_token=None,
            job_id=None,
            expires_at=current,
            heartbeat_at=current,
            updated_at=current,
        )
        .execution_options(synchronize_session=False)
    )
    return result.rowcount == 1


def _as_date(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _as_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value))
        return parsed if parsed.is_finite() and parsed >= 0 else None
    except (InvalidOperation, ValueError):
        return None


def _as_utc_datetime(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _has_recent_worker_activity(
    latest_job: CardbaseImportJob | None,
    latest_state: CardbaseImportState | None,
    now: datetime | None = None,
    stale_after_seconds: int = 120,
) -> bool:
    """Use database checkpoints as a cross-replica worker lease."""
    if latest_job is None or latest_job.status != "running":
        return False
    activity = latest_state.attempted_at if latest_state is not None else latest_job.started_at
    current = _as_utc_datetime(now or utc_now())
    return (current - _as_utc_datetime(activity)).total_seconds() < stale_after_seconds


def _cardbase_headers() -> dict[str, str]:
    key = os.getenv("CARDBASE_API_KEY")
    if not key:
        raise HTTPException(status_code=503, detail="Cardbase import is not configured.")
    # Verified against the live Cardbase endpoint: Bearer authentication unlocks
    # history older than the anonymous 30-day window.
    return {
        "Accept": "application/json",
        "Authorization": f"Bearer {key}",
        "User-Agent": "MERX-MTG-History/1.0",
    }


def _upsert_series(
    db: Session,
    scryfall_id: str,
    series_items: list[dict[str, Any]],
    cutoff: date,
) -> tuple[int, int]:
    parsed_points: list[tuple[str, str, str, str, date, Decimal]] = []
    observed_dates: set[date] = set()
    for series in series_items:
        if not isinstance(series, dict):
            continue
        vendor = str(series.get("vendor") or "unknown").strip().lower()[:40]
        finish = str(series.get("finish") or "unknown").strip().lower()[:20]
        price_type = str(series.get("price_type") or "unknown").strip().lower()[:30]
        currency = str(series.get("currency") or "unknown").strip().upper()[:8]
        points = series.get("points")
        if not isinstance(points, list):
            continue
        for point in points:
            if not isinstance(point, (list, tuple)) or len(point) < 2:
                continue
            observed_on = _as_date(point[0])
            raw_price = _as_decimal(point[1])
            if observed_on is None or observed_on < cutoff or raw_price is None:
                continue
            parsed_points.append((vendor, finish, price_type, currency, observed_on, raw_price))
            observed_dates.add(observed_on)

    if not parsed_points:
        return 0, 0

    # One bounded read per printing instead of one SELECT per historical
    # point. Cardbase typically returns hundreds of daily values per printing.
    existing_rows = db.scalars(
        select(ExternalPriceObservation).where(
            ExternalPriceObservation.scryfall_id == scryfall_id,
            ExternalPriceObservation.observed_on.in_(observed_dates),
        )
    ).all()
    existing_by_key = {
        (row.vendor, row.finish, row.price_type, row.currency, row.observed_on): row
        for row in existing_rows
    }

    inserted = 0
    updated = 0
    captured_at = utc_now()
    for vendor, finish, price_type, currency, observed_on, raw_price in parsed_points:
        key = (vendor, finish, price_type, currency, observed_on)
        existing = existing_by_key.get(key)
        if existing is None:
            existing = ExternalPriceObservation(
                scryfall_id=scryfall_id,
                vendor=vendor,
                finish=finish,
                price_type=price_type,
                currency=currency,
                observed_on=observed_on,
            )
            db.add(existing)
            existing_by_key[key] = existing
            inserted += 1
        else:
            updated += 1

        # Preserve the provider's exact numeric value. Cardbase examples
        # demonstrate mixed-looking scales; never assume cents vs dollars.
        existing.raw_price = raw_price
        existing.provider = "cardbase"
        existing.captured_at = captured_at
    return inserted, updated


def _history_coverage(db: Session, total: int, today: date | None = None) -> dict[str, Any]:
    """Measure usable TCGplayer USD retail history for active tracked printings."""
    current_day = today or datetime.now(timezone.utc).date()
    eligible = (
        ExternalPriceObservation.vendor == "tcgplayer",
        ExternalPriceObservation.price_type == "retail",
        ExternalPriceObservation.currency == "USD",
        ExternalPriceObservation.finish.in_(("normal", "nonfoil", "non-foil", "foil", "etched")),
    )
    window_days = (30, 90, 180)
    window_expressions: dict[int, tuple[Any, ...]] = {}
    select_expressions = []
    for days in window_days:
        cutoff = current_day - timedelta(days=days - 1)
        eligible_window = ExternalPriceObservation.observed_on >= cutoff
        expressions = (
            func.count(ExternalPriceObservation.id).filter(eligible_window).label(f"points_{days}d"),
            func.count(func.distinct(ExternalPriceObservation.scryfall_id)).filter(eligible_window).label(f"printings_{days}d"),
            func.count(func.distinct(ExternalPriceObservation.observed_on)).filter(eligible_window).label(f"dates_{days}d"),
            func.min(ExternalPriceObservation.observed_on).filter(eligible_window).label(f"first_{days}d"),
            func.max(ExternalPriceObservation.observed_on).filter(eligible_window).label(f"last_{days}d"),
        )
        window_expressions[days] = expressions
        select_expressions.extend(expressions)

    # One scan of the longest requested window computes all coverage windows.
    # The previous implementation scanned and aggregated the history three times.
    coverage_row = db.execute(
        select(*select_expressions)
        .select_from(ExternalPriceObservation)
        .join(TrackedPrinting, TrackedPrinting.scryfall_id == ExternalPriceObservation.scryfall_id)
        .where(
            TrackedPrinting.active.is_(True),
            ExternalPriceObservation.observed_on >= current_day - timedelta(days=179),
            *eligible,
        )
    ).one()

    windows: dict[str, Any] = {}
    for index, days in enumerate(window_days):
        points, printings, observed_dates, first_day, last_day = coverage_row[index * 5:(index + 1) * 5]
        windows[f"{days}d"] = {
            "eligible_price_points": int(points or 0),
            "printings_with_history": int(printings or 0),
            "printings_without_history": max(0, total - int(printings or 0)),
            "coverage_percent": round((int(printings or 0) / total) * 100, 1) if total else 100.0,
            "distinct_observation_dates": int(observed_dates or 0),
            "first_observation": first_day.isoformat() if first_day else None,
            "last_observation": last_day.isoformat() if last_day else None,
        }

    breakdown_rows = db.execute(
        select(
            ExternalPriceObservation.vendor,
            ExternalPriceObservation.finish,
            ExternalPriceObservation.price_type,
            ExternalPriceObservation.currency,
            func.count(ExternalPriceObservation.id),
            func.count(func.distinct(ExternalPriceObservation.scryfall_id)),
        )
        .select_from(ExternalPriceObservation)
        .join(TrackedPrinting, TrackedPrinting.scryfall_id == ExternalPriceObservation.scryfall_id)
        .where(TrackedPrinting.active.is_(True))
        .group_by(
            ExternalPriceObservation.vendor,
            ExternalPriceObservation.finish,
            ExternalPriceObservation.price_type,
            ExternalPriceObservation.currency,
        )
        .order_by(ExternalPriceObservation.vendor, ExternalPriceObservation.finish)
    ).all()
    return {
        "eligible_series_policy": {
            "vendor": "tcgplayer",
            "price_type": "retail",
            "currency": "USD",
            "finishes": ["normal", "nonfoil", "non-foil", "foil", "etched"],
            "note": "Coverage counts only series currently eligible for the USD price-history loader; raw non-USD, buylist, and other vendor series remain archived but excluded.",
        },
        "windows": windows,
        "active_printing_series_breakdown": [
            {
                "vendor": vendor,
                "finish": finish,
                "price_type": price_type,
                "currency": currency,
                "price_points": int(points),
                "printings": int(printings),
            }
            for vendor, finish, price_type, currency, points, printings in breakdown_rows
        ],
    }


def _progress_summary(total: int, state_counts: dict[str, int]) -> dict[str, int | float]:
    """Build progress from per-printing checkpoints, scoped by active tracking."""
    completed = max(0, int(state_counts.get("completed", 0)))
    failed = max(0, int(state_counts.get("failed", 0)))
    running = max(0, int(state_counts.get("running", 0)))
    pending = max(0, int(state_counts.get("pending", 0)))
    known = completed + failed + running + pending
    not_started = max(0, total - known)
    processed = completed + failed
    return {
        "tracked_printings": total,
        "completed_printings": completed,
        "failed_printings": failed,
        "running_printings": running,
        "pending_printings": pending,
        "not_started_printings": not_started,
        "processed_printings": processed,
        "remaining_printings": max(0, total - completed),
        "retryable_printings": failed + running + pending + not_started,
        "progress_percent": round((processed / total) * 100, 1) if total else 100.0,
    }


def _upsert_mtgjson_points(db: Session, points: list[MTGJSONPricePoint]) -> int:
    """Upsert verified MTGJSON TCGplayer USD retail points in bounded batches."""
    captured_at = utc_now()
    deduplicated: dict[tuple[str, str, str, str, date], dict[str, Any]] = {}
    for point in points:
        key = (point.scryfall_id, "tcgplayer", point.finish, "retail", point.observed_on)
        deduplicated[key] = {
            "scryfall_id": point.scryfall_id,
            "vendor": "tcgplayer",
            "finish": point.finish,
            "price_type": "retail",
            "currency": "USD",
            "observed_on": point.observed_on,
            "raw_price": Decimal(str(point.price)),
            "provider": "mtgjson",
            "captured_at": captured_at,
        }
    if not deduplicated:
        return 0

    dialect = db.get_bind().dialect.name
    insert_factory = pg_insert if dialect == "postgresql" else sqlite_insert if dialect == "sqlite" else None
    if insert_factory is None:
        raise HTTPException(status_code=500, detail=f"Unsupported database dialect for MTGJSON upsert: {dialect}")
    statement = insert_factory(ExternalPriceObservation).values(list(deduplicated.values()))
    statement = statement.on_conflict_do_update(
        index_elements=[
            ExternalPriceObservation.scryfall_id,
            ExternalPriceObservation.vendor,
            ExternalPriceObservation.finish,
            ExternalPriceObservation.price_type,
            ExternalPriceObservation.currency,
            ExternalPriceObservation.observed_on,
        ],
        set_={
            "raw_price": statement.excluded.raw_price,
            "provider": "mtgjson",
            "captured_at": captured_at,
        },
    )
    db.execute(statement)
    return len(deduplicated)


def _select_mtgjson_refresh_scope(
    db: Session,
    limit: int = 200,
    today: date | None = None,
) -> list[dict[str, Any]]:
    """Choose unimported actively priced printings across the market universe first."""
    current_day = today or utc_now().date()
    price_cutoff = current_day - timedelta(days=7)
    history_cutoff = current_day - timedelta(days=89)
    recent_mtgjson = select(ExternalPriceObservation.scryfall_id).where(
        ExternalPriceObservation.vendor == "tcgplayer",
        ExternalPriceObservation.price_type == "retail",
        ExternalPriceObservation.currency == "USD",
        ExternalPriceObservation.provider == "mtgjson",
        ExternalPriceObservation.observed_on >= history_cutoff,
    )
    latest_dates = (
        select(
            PriceObservation.scryfall_id.label("scryfall_id"),
            func.max(PriceObservation.observed_on).label("latest_day"),
        )
        .where(PriceObservation.observed_on >= price_cutoff)
        .group_by(PriceObservation.scryfall_id)
        .subquery()
    )
    latest_prices = (
        select(
            PriceObservation.scryfall_id.label("scryfall_id"),
            PriceObservation.market_usd.label("market_usd"),
            PriceObservation.foil_usd.label("foil_usd"),
            PriceObservation.etched_usd.label("etched_usd"),
        )
        .join(
            latest_dates,
            and_(
                PriceObservation.scryfall_id == latest_dates.c.scryfall_id,
                PriceObservation.observed_on == latest_dates.c.latest_day,
            ),
        )
        .subquery()
    )
    current_price = case(
        (latest_prices.c.market_usd > 0, latest_prices.c.market_usd),
        (latest_prices.c.foil_usd > 0, latest_prices.c.foil_usd),
        else_=latest_prices.c.etched_usd,
    )
    # Round-robin across four price bands within each scope. This prevents
    # expensive staples from consuming the entire bounded history-import
    # cohort while low-cost breakout candidates wait indefinitely.
    price_tier = case(
        (current_price < Decimal("1"), 0),
        (current_price < Decimal("5"), 1),
        (current_price < Decimal("20"), 2),
        else_=3,
    )
    tier_rank = func.row_number().over(
        partition_by=(TrackedPrinting.scope, price_tier),
        order_by=(
            current_price.desc(),
            TrackedPrinting.last_seen_at.desc(),
            TrackedPrinting.scryfall_id.asc(),
        ),
    ).label("tier_rank")
    eligible = (
        select(
            TrackedPrinting.scryfall_id.label("scryfall_id"),
            TrackedPrinting.name.label("name"),
            TrackedPrinting.set_code.label("set_code"),
            TrackedPrinting.collector_number.label("collector_number"),
            TrackedPrinting.scope.label("scope"),
            current_price.label("current_price"),
            price_tier.label("price_tier"),
            tier_rank,
        )
        .join(latest_prices, latest_prices.c.scryfall_id == TrackedPrinting.scryfall_id)
        .where(
            TrackedPrinting.active.is_(True),
            or_(
                latest_prices.c.market_usd > 0,
                latest_prices.c.foil_usd > 0,
                latest_prices.c.etched_usd > 0,
            ),
            ~TrackedPrinting.scryfall_id.in_(recent_mtgjson),
        )
        .subquery()
    )
    rows = db.execute(
        select(eligible)
        .order_by(
            case((eligible.c.scope == "market", 0), else_=1),
            eligible.c.tier_rank.asc(),
            eligible.c.price_tier.asc(),
            eligible.c.current_price.desc(),
            eligible.c.scryfall_id.asc(),
        )
        .limit(limit)
    ).all()
    return [
        {
            "scryfall_id": row.scryfall_id,
            "name": row.name,
            "set_code": row.set_code,
            "collector_number": row.collector_number,
            "current_price": float(row.current_price) if row.current_price is not None else None,
            "scope": row.scope,
        }
        for row in rows
    ]


@router.get("/mtgjson/scope", dependencies=[Depends(require_ingestion_token)])
def mtgjson_history_scope(
    limit: int = Query(default=200, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return a bounded, forecast-independent cohort for recent MTGJSON history."""
    printings = _select_mtgjson_refresh_scope(db, limit=limit)
    return {
        "status": "selected",
        "selection_policy": "active_printings_with_prices_in_last_7_days; user_collection_first; highest_current_price_first; exclude_mtgjson_history_within_90_days",
        "limit": limit,
        "printings": printings,
    }


@router.get("/jobs/{job_id}/scope", dependencies=[Depends(require_ingestion_token)])
def cardbase_job_scope(job_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return the bounded printing scope saved with a completed Cardbase job."""
    job = db.get(CardbaseImportJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Cardbase import job not found.")
    scope_ids = list(dict.fromkeys(job.scope_ids or []))
    if len(scope_ids) > 500:
        raise HTTPException(status_code=413, detail="Job scope is too large for a targeted history import.")
    rows = db.scalars(
        select(TrackedPrinting).where(TrackedPrinting.scryfall_id.in_(scope_ids))
    ).all() if scope_ids else []
    by_id = {row.scryfall_id: row for row in rows}
    return {
        "job_id": job.id,
        "status": job.status,
        "printings": [
            {
                "scryfall_id": printing_id,
                "name": by_id[printing_id].name,
                "set_code": by_id[printing_id].set_code,
                "collector_number": by_id[printing_id].collector_number,
            }
            for printing_id in scope_ids if printing_id in by_id
        ],
    }


@router.post("/mtgjson/import", dependencies=[Depends(require_ingestion_token)])
def import_mtgjson_history(payload: MTGJSONImportRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Import current MTGJSON TCGplayer USD retail history without mixing providers."""
    today = datetime.now(timezone.utc).date()
    if payload.source_build_date < today - timedelta(days=7) or payload.source_build_date > today + timedelta(days=1):
        raise HTTPException(status_code=422, detail="MTGJSON build date is stale or unexpectedly in the future.")

    requested_ids = {point.scryfall_id for point in payload.points}
    active_ids = set(db.scalars(
        select(TrackedPrinting.scryfall_id).where(
            TrackedPrinting.active.is_(True),
            TrackedPrinting.scryfall_id.in_(requested_ids),
        )
    ).all())
    unknown_ids = requested_ids - active_ids
    if unknown_ids:
        raise HTTPException(status_code=422, detail=f"MTGJSON payload contains {len(unknown_ids)} inactive or unknown printings.")

    cutoff = payload.source_build_date - timedelta(days=89)
    eligible_points = [
        point for point in payload.points
        if cutoff <= point.observed_on <= payload.source_build_date
    ]
    if not eligible_points:
        raise HTTPException(status_code=422, detail="MTGJSON payload contains no points inside its 90-day history window.")
    latest_observation = max(point.observed_on for point in eligible_points)
    if latest_observation < payload.source_build_date - timedelta(days=7):
        raise HTTPException(status_code=422, detail="MTGJSON history does not contain a sufficiently recent observation.")

    imported = _upsert_mtgjson_points(db, eligible_points)
    db.commit()
    return {
        "status": "imported",
        "provider": "mtgjson",
        "vendor": "tcgplayer",
        "price_type": "retail",
        "currency": "USD",
        "source_build_date": payload.source_build_date.isoformat(),
        "latest_observation": latest_observation.isoformat(),
        "printings": len(requested_ids),
        "points_upserted": imported,
    }


@router.get("/status", dependencies=[Depends(require_ingestion_token)])
def cardbase_import_status(db: Session = Depends(get_db)) -> dict[str, Any]:
    total = int(db.scalar(select(func.count()).select_from(TrackedPrinting).where(TrackedPrinting.active.is_(True))) or 0)
    state_rows = db.execute(
        select(CardbaseImportState.status, func.count())
        .join(TrackedPrinting, TrackedPrinting.scryfall_id == CardbaseImportState.scryfall_id)
        .where(TrackedPrinting.active.is_(True))
        .group_by(CardbaseImportState.status)
    ).all()
    state_counts = {str(status): int(count) for status, count in state_rows}
    progress = _progress_summary(total, state_counts)
    imported_points = int(db.scalar(
        select(func.count())
        .select_from(ExternalPriceObservation)
        .join(TrackedPrinting, TrackedPrinting.scryfall_id == ExternalPriceObservation.scryfall_id)
        .where(TrackedPrinting.active.is_(True))
    ) or 0)
    distinct_printings = int(db.scalar(
        select(func.count(func.distinct(ExternalPriceObservation.scryfall_id)))
        .select_from(ExternalPriceObservation)
        .join(TrackedPrinting, TrackedPrinting.scryfall_id == ExternalPriceObservation.scryfall_id)
        .where(TrackedPrinting.active.is_(True))
    ) or 0)
    latest = db.scalar(select(CardbaseImportState).join(
        TrackedPrinting, TrackedPrinting.scryfall_id == CardbaseImportState.scryfall_id
    ).where(TrackedPrinting.active.is_(True)).order_by(CardbaseImportState.attempted_at.desc()).limit(1))
    latest_job = db.scalar(select(CardbaseImportJob).order_by(CardbaseImportJob.id.desc()).limit(1))
    return {
        "provider": "cardbase",
        **progress,
        "state_counts": state_counts,
        "printings_with_history": distinct_printings,
        "historical_price_points": imported_points,
        "latest_attempt": {
            "scryfall_id": latest.scryfall_id,
            "status": latest.status,
            "attempted_at": latest.attempted_at.isoformat() if latest.attempted_at else None,
            "history_begins": latest.history_begins.isoformat() if latest.history_begins else None,
            "as_of": latest.as_of.isoformat() if latest.as_of else None,
            "series_count": latest.series_count,
            "point_count": latest.point_count,
            "error": latest.error_message,
        } if latest else None,
        "latest_job": {
            "id": latest_job.id,
            "status": latest_job.status,
            "days": latest_job.days,
            "started_at": latest_job.started_at.isoformat(),
            "finished_at": latest_job.finished_at.isoformat() if latest_job.finished_at else None,
            "attempted_printings": latest_job.attempted_printings,
            "failed_printings": latest_job.failed_printings,
            "imported_points": latest_job.imported_points,
            "error": latest_job.error_message,
        } if latest_job else None,
        "worker_running": _worker_scheduled or _import_lock.locked() or _has_recent_worker_activity(latest_job, latest),
        "last_worker_activity_at": (latest.attempted_at.isoformat() if latest else latest_job.started_at.isoformat() if latest_job else None),
        "history_coverage": _history_coverage(db, total),
        "price_unit_policy": "MTGJSON TCGplayer retail USD history is dollar-denominated. Cardbase raw values remain unscaled and are excluded from forecasts for a printing when MTGJSON history exists.",
    }


class _RequestPacer:
    """Space request starts to stay below Cardbase's 60/minute limit."""
    def __init__(self, interval_seconds: float) -> None:
        self.interval_seconds = interval_seconds
        self._last_started = 0.0
        self._lock = asyncio.Lock()

    async def wait_turn(self) -> None:
        async with self._lock:
            loop = asyncio.get_running_loop()
            delay = self.interval_seconds - (loop.time() - self._last_started)
            if delay > 0:
                await asyncio.sleep(delay)
            self._last_started = loop.time()


async def _fetch_cardbase_response(
    client: httpx.AsyncClient,
    printing: TrackedPrinting,
    headers: dict[str, str],
    semaphore: asyncio.Semaphore,
    pacer: _RequestPacer,
) -> httpx.Response:
    async with semaphore:
        await pacer.wait_turn()
        return await client.get(
            CARDBASE_PRICE_URL.format(scryfall_id=printing.scryfall_id),
            headers=headers,
        )


async def _import_batch(
    db: Session,
    limit: int,
    days: int,
    retry_failed: bool,
    printing_ids: list[str] | None = None,
) -> dict[str, Any]:
    headers = _cardbase_headers()
    cutoff = datetime.now(timezone.utc).date() - timedelta(days=days - 1)

    if printing_ids is not None:
        candidate_query = select(TrackedPrinting).where(
            TrackedPrinting.active.is_(True),
            TrackedPrinting.scryfall_id.in_(list(dict.fromkeys(printing_ids))),
        )
        if retry_failed:
            candidate_query = candidate_query.join(
                CardbaseImportState,
                CardbaseImportState.scryfall_id == TrackedPrinting.scryfall_id,
            ).where(CardbaseImportState.status == "failed")
        candidates = list(db.scalars(
            candidate_query.order_by(TrackedPrinting.scryfall_id.asc()).limit(limit)
        ).all())
    else:
        attempted = select(CardbaseImportState.scryfall_id)
        if not retry_failed:
            attempted = attempted.where(CardbaseImportState.status.in_(("completed", "failed")))
        else:
            attempted = attempted.where(CardbaseImportState.status == "completed")
        candidates = list(db.scalars(
            select(TrackedPrinting)
            .where(TrackedPrinting.active.is_(True), ~TrackedPrinting.scryfall_id.in_(attempted))
            .order_by(TrackedPrinting.scryfall_id.asc())
            .limit(limit)
        ).all())

    if not candidates:
        return {
            "status": "complete" if not retry_failed else "no_retryable_printings",
            "attempted": 0,
            "inserted_points": 0,
            "updated_points": 0,
            "days": days,
            "message": "No pending printings remain in this import pass.",
        }

    attempted_count = len(candidates)
    completed_count = 0
    failed_count = 0
    inserted_total = 0
    updated_total = 0
    point_total = 0
    rate_limited = False
    errors: list[dict[str, str]] = []

    # Commit checkpoints before network calls. If the process is interrupted,
    # running rows are eligible for retry by the next worker.
    for printing in candidates:
        state = db.get(CardbaseImportState, printing.scryfall_id)
        if state is None:
            state = CardbaseImportState(scryfall_id=printing.scryfall_id, status="running")
            db.add(state)
        state.status = "running"
        state.attempted_at = utc_now()
        state.error_message = None
    db.commit()

    semaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)
    pacer = _RequestPacer(REQUEST_INTERVAL_SECONDS)

    async with httpx.AsyncClient(
        timeout=25,
        follow_redirects=True,
        limits=httpx.Limits(max_connections=MAX_CONCURRENT_REQUESTS, max_keepalive_connections=MAX_CONCURRENT_REQUESTS),
    ) as client:
        responses = await asyncio.gather(
            *(_fetch_cardbase_response(client, printing, headers, semaphore, pacer) for printing in candidates),
            return_exceptions=True,
        )

        # Network requests are concurrent; all database writes stay sequential
        # on the single SQLAlchemy Session.
        for printing, result in zip(candidates, responses):
            state = db.get(CardbaseImportState, printing.scryfall_id)
            try:
                if isinstance(result, BaseException):
                    raise result
                response = result
                if response.status_code == 429:
                    retry_after = response.headers.get("Retry-After", "unknown")
                    rate_limited = True
                    message = f"Cardbase rate limit reached (Retry-After: {retry_after}); this printing is queued for retry."
                    state.status = "pending"
                    state.error_message = message[:1000]
                    state.attempted_at = utc_now()
                    db.commit()
                    errors.append({"scryfall_id": printing.scryfall_id, "error": message[:220]})
                    continue
                if response.status_code in (401, 403):
                    raise HTTPException(status_code=502, detail="Cardbase rejected the configured API key. Check the Railway CARDBASE_API_KEY value.")
                response.raise_for_status()
                payload = response.json()
                data = payload.get("data") if isinstance(payload, dict) else None
                if not isinstance(data, dict) or str(data.get("scryfall_id") or "") != printing.scryfall_id:
                    raise ValueError("Cardbase response did not match the requested Scryfall printing.")
                series_items = data.get("series") if isinstance(data.get("series"), list) else []
                inserted, updated = _upsert_series(db, printing.scryfall_id, series_items, cutoff)
                state.status = "completed"
                state.history_begins = _as_date((payload.get("meta") or {}).get("history_begins"))
                state.as_of = _as_date((payload.get("meta") or {}).get("as_of"))
                state.series_count = len(series_items)
                state.point_count = inserted + updated
                state.imported_at = utc_now()
                state.error_message = None
                db.commit()
                completed_count += 1
                inserted_total += inserted
                updated_total += updated
                point_total += inserted + updated
            except HTTPException:
                db.rollback()
                state = db.get(CardbaseImportState, printing.scryfall_id)
                if state:
                    state.status = "failed"
                    state.error_message = "Cardbase authentication failed."
                    state.attempted_at = utc_now()
                    db.commit()
                raise
            except Exception as exc:
                db.rollback()
                state = db.get(CardbaseImportState, printing.scryfall_id)
                if state is None:
                    state = CardbaseImportState(scryfall_id=printing.scryfall_id, status="failed")
                    db.add(state)
                state.status = "failed"
                state.error_message = str(exc)[:1000]
                state.attempted_at = utc_now()
                db.commit()
                failed_count += 1
                errors.append({"scryfall_id": printing.scryfall_id, "error": str(exc)[:220]})

    return {
        "status": "rate_limited" if rate_limited else "partial" if failed_count else "completed",
        "attempted": attempted_count,
        "completed": completed_count,
        "failed": failed_count,
        "inserted_points": inserted_total,
        "updated_points": updated_total,
        "points_processed": point_total,
        "days": days,
        "cutoff": cutoff.isoformat(),
        "errors": errors,
        "resume": "Call this endpoint again to continue. Completed printings are skipped; pass retry_failed=true to retry failed printings.",
        "price_unit_policy": "Raw Cardbase values are preserved as supplied. No currency or minor-unit conversion is assumed.",
    }

@router.post("/import", dependencies=[Depends(require_ingestion_token)])
async def import_cardbase_history(
    limit: int = Query(default=20, ge=1, le=MAX_BATCH_SIZE),
    days: int = Query(default=183, ge=30, le=365),
    retry_failed: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Import one bounded batch; repeat to resume from the next printing."""
    return await _import_batch(db, limit, days, retry_failed)


async def _run_full_import(job_id: int, days: int, owner_token: str) -> None:
    global _worker_scheduled
    factory = get_session_factory()
    try:
        async with _import_lock:
            with factory() as db:
                if not _heartbeat_cardbase_worker_lease(db, owner_token, job_id):
                    return
                job = db.get(CardbaseImportJob, job_id)
                if job is None:
                    raise RuntimeError("Cardbase import job checkpoint disappeared.")
                job.error_message = None
                db.commit()
                paused_for_rate_limit = False
                failed_retry_pass_used = False
                while True:
                    result = await _import_batch(db, MAX_BATCH_SIZE, days, False)
                    if not _heartbeat_cardbase_worker_lease(db, owner_token, job_id):
                        return
                    job = db.get(CardbaseImportJob, job_id)
                    if job is None:
                        raise RuntimeError("Cardbase import job checkpoint disappeared.")
                    job.attempted_printings += int(result.get("attempted", 0))
                    job.failed_printings += int(result.get("failed", 0))
                    job.imported_points += int(result.get("points_processed", 0))
                    if result.get("status") == "rate_limited":
                        job.error_message = "Cardbase rate limit reached; the checkpointed worker will retry after its cooldown."
                        job.status = "running"
                        job.finished_at = None
                        paused_for_rate_limit = True
                        db.commit()
                        break
                    db.commit()
                    if int(result.get("attempted", 0)) == 0:
                        if failed_retry_pass_used:
                            break
                        failed_retry_pass_used = True
                        retry_result = await _import_batch(db, MAX_BATCH_SIZE, days, True)
                        if not _heartbeat_cardbase_worker_lease(db, owner_token, job_id):
                            return
                        job = db.get(CardbaseImportJob, job_id)
                        if job is None:
                            raise RuntimeError("Cardbase import job checkpoint disappeared.")
                        job.attempted_printings += int(retry_result.get("attempted", 0))
                        job.failed_printings += int(retry_result.get("failed", 0))
                        job.imported_points += int(retry_result.get("points_processed", 0))
                        if retry_result.get("status") == "rate_limited":
                            job.error_message = "Cardbase rate limit reached during the failed-printing retry; the checkpointed worker will retry after its cooldown."
                            job.status = "running"
                            job.finished_at = None
                            paused_for_rate_limit = True
                            db.commit()
                            break
                        db.commit()
                        if int(retry_result.get("attempted", 0)) == 0:
                            break
                        await asyncio.sleep(0.5)
                        continue
                    await asyncio.sleep(0.5)
                if not _heartbeat_cardbase_worker_lease(db, owner_token, job_id):
                    return
                job = db.get(CardbaseImportJob, job_id)
                if job and not paused_for_rate_limit:
                    job.failed_printings = int(db.scalar(
                        select(func.count())
                        .select_from(CardbaseImportState)
                        .join(TrackedPrinting, TrackedPrinting.scryfall_id == CardbaseImportState.scryfall_id)
                        .where(
                            TrackedPrinting.active.is_(True),
                            CardbaseImportState.status == "failed",
                        )
                    ) or 0)
                    job.status = "completed" if job.failed_printings == 0 else "completed_with_errors"
                    job.finished_at = utc_now()
                    db.commit()
    except Exception as exc:
        with factory() as db:
            if _heartbeat_cardbase_worker_lease(db, owner_token, job_id):
                job = db.get(CardbaseImportJob, job_id)
                if job:
                    job.status = "failed"
                    job.error_message = str(exc)[:1000]
                    job.finished_at = utc_now()
                    db.commit()
    finally:
        try:
            with factory() as db:
                _release_cardbase_worker_lease(db, owner_token, job_id)
                db.commit()
        except Exception:
            # The lease expires automatically if the database is unavailable.
            pass
        _worker_scheduled = False


async def _run_candidate_refresh(
    job_id: int,
    days: int,
    printing_ids: list[str],
    owner_token: str,
) -> None:
    """Refresh only a persisted shortlist cohort, with one bounded failed retry."""
    global _worker_scheduled
    factory = get_session_factory()
    try:
        async with _import_lock:
            with factory() as db:
                if not _heartbeat_cardbase_worker_lease(db, owner_token, job_id):
                    return
                job = db.get(CardbaseImportJob, job_id)
                if job is None:
                    raise RuntimeError("Cardbase candidate refresh checkpoint disappeared.")
                job.error_message = None
                db.commit()

                result = await _import_batch(
                    db, len(printing_ids), days, False, printing_ids=printing_ids
                )
                if not _heartbeat_cardbase_worker_lease(db, owner_token, job_id):
                    return
                job = db.get(CardbaseImportJob, job_id)
                if job is None:
                    raise RuntimeError("Cardbase candidate refresh checkpoint disappeared.")
                job.attempted_printings += int(result.get("attempted", 0))
                job.failed_printings += int(result.get("failed", 0))
                job.imported_points += int(result.get("points_processed", 0))
                if result.get("status") == "rate_limited":
                    job.status = "running"
                    job.finished_at = None
                    job.error_message = "Cardbase rate limit reached; the bounded candidate cohort will resume after cooldown."
                    db.commit()
                    return
                db.commit()

                failed_ids = list(db.scalars(
                    select(CardbaseImportState.scryfall_id).where(
                        CardbaseImportState.scryfall_id.in_(printing_ids),
                        CardbaseImportState.status == "failed",
                    )
                ).all())
                if failed_ids:
                    retry_result = await _import_batch(
                        db, len(failed_ids), days, True, printing_ids=failed_ids
                    )
                    if not _heartbeat_cardbase_worker_lease(db, owner_token, job_id):
                        return
                    job = db.get(CardbaseImportJob, job_id)
                    if job is None:
                        raise RuntimeError("Cardbase candidate refresh checkpoint disappeared.")
                    job.attempted_printings += int(retry_result.get("attempted", 0))
                    job.failed_printings += int(retry_result.get("failed", 0))
                    job.imported_points += int(retry_result.get("points_processed", 0))
                    if retry_result.get("status") == "rate_limited":
                        job.status = "running"
                        job.finished_at = None
                        job.error_message = "Cardbase rate limit reached during the bounded retry; the cohort will resume after cooldown."
                        db.commit()
                        return
                    db.commit()

                if not _heartbeat_cardbase_worker_lease(db, owner_token, job_id):
                    return
                job = db.get(CardbaseImportJob, job_id)
                if job:
                    job.failed_printings = int(db.scalar(
                        select(func.count())
                        .select_from(CardbaseImportState)
                        .where(
                            CardbaseImportState.scryfall_id.in_(printing_ids),
                            CardbaseImportState.status == "failed",
                        )
                    ) or 0)
                    job.status = "completed" if job.failed_printings == 0 else "completed_with_errors"
                    job.finished_at = utc_now()
                    db.commit()
    except Exception as exc:
        with factory() as db:
            if _heartbeat_cardbase_worker_lease(db, owner_token, job_id):
                job = db.get(CardbaseImportJob, job_id)
                if job:
                    job.status = "failed"
                    job.error_message = str(exc)[:1000]
                    job.finished_at = utc_now()
                    db.commit()
    finally:
        try:
            with factory() as db:
                _release_cardbase_worker_lease(db, owner_token, job_id)
                db.commit()
        except Exception:
            pass
        _worker_scheduled = False


async def _cardbase_worker_watchdog() -> None:
    """Resume a checkpointed import only after acquiring its database lease."""
    global _worker_scheduled
    while True:
        await asyncio.sleep(30)
        if _worker_scheduled or _import_lock.locked():
            continue
        try:
            factory = get_session_factory()
            job_id = None
            days = 183
            scope_ids = None
            owner_token = secrets.token_urlsafe(32)
            with factory() as db:
                latest_job = db.scalar(select(CardbaseImportJob).order_by(CardbaseImportJob.id.desc()).limit(1))
                latest_state = db.scalar(select(CardbaseImportState).order_by(CardbaseImportState.attempted_at.desc()).limit(1))
                if (
                    latest_job and latest_job.status == "running"
                    and not _has_recent_worker_activity(latest_job, latest_state)
                    and _acquire_cardbase_worker_lease(db, owner_token, latest_job.id)
                ):
                    db.commit()
                    job_id = latest_job.id
                    days = latest_job.days
                    scope_ids = latest_job.scope_ids
                    _worker_scheduled = True
                else:
                    db.rollback()
            if job_id is not None:
                if scope_ids:
                    await _run_candidate_refresh(job_id, days, scope_ids, owner_token)
                else:
                    await _run_full_import(job_id, days, owner_token)
        except Exception:
            continue


@router.on_event("startup")
async def start_cardbase_worker_watchdog() -> None:
    global _watchdog_task
    if _watchdog_task is None or _watchdog_task.done():
        _watchdog_task = asyncio.create_task(_cardbase_worker_watchdog())


@router.post("/import/start", dependencies=[Depends(require_ingestion_token)])
def start_full_cardbase_import(
    background_tasks: BackgroundTasks,
    days: int = Query(default=183, ge=30, le=365),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Start or resume a durable full import under a cross-process database lease."""
    global _worker_scheduled
    latest = db.scalar(select(CardbaseImportJob).order_by(CardbaseImportJob.id.desc()).limit(1))
    latest_state = db.scalar(select(CardbaseImportState).order_by(CardbaseImportState.attempted_at.desc()).limit(1))
    if _worker_scheduled or _import_lock.locked() or _has_recent_worker_activity(latest, latest_state):
        return {"status": "already_running", "job_id": latest.id if latest else None}

    owner_token = secrets.token_urlsafe(32)
    if latest and latest.status == "running":
        if not _acquire_cardbase_worker_lease(db, owner_token, latest.id):
            db.rollback()
            return {"status": "already_running", "job_id": latest.id}
        db.commit()
        _worker_scheduled = True
        if latest.scope_ids:
            background_tasks.add_task(_run_candidate_refresh, latest.id, latest.days, latest.scope_ids, owner_token)
        else:
            background_tasks.add_task(_run_full_import, latest.id, latest.days, owner_token)
        return {
            "status": "resumed",
            "job_id": latest.id,
            "days": latest.days,
            "message": "The checkpointed import resumed after acquiring the database worker lease.",
        }

    job = CardbaseImportJob(status="running", days=days, started_at=utc_now())
    db.add(job)
    db.flush()
    if not _acquire_cardbase_worker_lease(db, owner_token, job.id):
        db.rollback()
        return {"status": "already_running", "job_id": latest.id if latest else None}
    db.commit()
    db.refresh(job)
    _worker_scheduled = True
    background_tasks.add_task(_run_full_import, job.id, days, owner_token)
    return {
        "status": "started",
        "job_id": job.id,
        "days": days,
        "message": "Background import started under a database-backed lease. Progress is durable per printing and can resume after interruption.",
    }

def _select_candidate_refresh_scope(
    db: Session,
    signals: list[dict[str, Any]],
    now: datetime | None = None,
    limit: int = 10,
    refresh_interval_days: int = 7,
) -> tuple[list[str], int, int]:
    candidate_ids = list(dict.fromkeys(
        str(item.get("printing_id")) for item in signals if item.get("printing_id")
    ))
    if not candidate_ids:
        return [], 0, 0
    refresh_cutoff = (now or utc_now()) - timedelta(days=refresh_interval_days)
    recently_refreshed = set(db.scalars(
        select(CardbaseImportState.scryfall_id).where(
            CardbaseImportState.scryfall_id.in_(candidate_ids),
            CardbaseImportState.status == "completed",
            CardbaseImportState.imported_at >= refresh_cutoff,
        )
    ).all())
    due_signals = [
        item for item in signals
        if item.get("printing_id") and str(item["printing_id"]) not in recently_refreshed
    ]
    upside = [item for item in due_signals if item.get("opportunity_direction") == "upside"]
    downside = [item for item in due_signals if item.get("opportunity_direction") == "downside"]
    selected = upside[:limit // 2] + downside[:limit // 2]
    selected_ids = {str(item["printing_id"]) for item in selected}
    remaining = sorted(
        (item for item in due_signals if str(item["printing_id"]) not in selected_ids),
        key=lambda item: (
            float(item.get("impact_score") or 0),
            float(item.get("confidence_pct") or 0),
        ),
        reverse=True,
    )
    selected.extend(remaining[:max(0, limit - len(selected))])
    ids = list(dict.fromkeys(str(item["printing_id"]) for item in selected))[:limit]
    upside_count = sum(1 for item in selected if item.get("opportunity_direction") == "upside")
    downside_count = sum(1 for item in selected if item.get("opportunity_direction") == "downside")
    return ids, upside_count, downside_count


def _select_independent_refresh_scope(
    db: Session,
    now: datetime | None = None,
    limit: int = 25,
    refresh_interval_days: int = 7,
) -> list[str]:
    """Select a bounded history-refresh cohort without depending on forecast signals."""
    refresh_cutoff = (now or utc_now()) - timedelta(days=refresh_interval_days)
    recently_attempted = select(CardbaseImportState.scryfall_id).where(
        CardbaseImportState.attempted_at >= refresh_cutoff,
    )
    rows = db.scalars(
        select(TrackedPrinting)
        .outerjoin(
            CardbaseImportState,
            CardbaseImportState.scryfall_id == TrackedPrinting.scryfall_id,
        )
        .where(
            TrackedPrinting.active.is_(True),
            ~TrackedPrinting.scryfall_id.in_(recently_attempted),
        )
        .order_by(
            case((TrackedPrinting.scope == "user", 0), else_=1),
            case((CardbaseImportState.imported_at.is_(None), 0), else_=1),
            CardbaseImportState.imported_at.asc(),
            TrackedPrinting.last_seen_at.desc(),
            TrackedPrinting.scryfall_id.asc(),
        )
        .limit(limit)
    ).all()
    return [printing.scryfall_id for printing in rows]


@router.post("/refresh-stale", dependencies=[Depends(require_ingestion_token)])
def start_independent_cardbase_refresh(
    background_tasks: BackgroundTasks,
    limit: int = Query(default=25, ge=1, le=MAX_BATCH_SIZE),
    days: int = Query(default=180, ge=30, le=365),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Refresh stale history for a bounded, independently selected market cohort."""
    global _worker_scheduled
    latest = db.scalar(select(CardbaseImportJob).order_by(CardbaseImportJob.id.desc()).limit(1))
    latest_state = db.scalar(select(CardbaseImportState).order_by(CardbaseImportState.attempted_at.desc()).limit(1))
    if (
        _worker_scheduled or _import_lock.locked()
        or (latest is not None and latest.status == "running")
        or _has_recent_worker_activity(latest, latest_state)
    ):
        return {"status": "already_running", "job_id": latest.id if latest else None}

    selected_ids = _select_independent_refresh_scope(db, limit=limit)
    if not selected_ids:
        return {
            "status": "no_stale_printings",
            "refresh_limit": limit,
            "refresh_interval_days": 7,
            "message": "Every active printing has been attempted within the refresh interval.",
        }

    owner_token = secrets.token_urlsafe(32)
    job = CardbaseImportJob(
        status="running",
        days=days,
        started_at=utc_now(),
        scope_ids=selected_ids,
    )
    db.add(job)
    db.flush()
    if not _acquire_cardbase_worker_lease(db, owner_token, job.id):
        db.rollback()
        return {"status": "already_running", "job_id": latest.id if latest else None}
    db.commit()
    db.refresh(job)
    _worker_scheduled = True
    background_tasks.add_task(
        _run_candidate_refresh, job.id, job.days, selected_ids, owner_token
    )
    return {
        "status": "started",
        "job_id": job.id,
        "days": job.days,
        "refreshing_printings": len(selected_ids),
        "refresh_limit": limit,
        "refresh_interval_days": 7,
        "selection_policy": "user-tracked-first; oldest Cardbase import first; recently observed printings next",
        "message": "Refreshing a small independent cohort; this path does not require forecast candidates.",
    }



@router.post("/refresh-candidates", dependencies=[Depends(require_ingestion_token)])
def start_candidate_cardbase_refresh(
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Refresh a small, balanced cohort of high-impact market candidates."""
    global _worker_scheduled
    latest = db.scalar(select(CardbaseImportJob).order_by(CardbaseImportJob.id.desc()).limit(1))
    latest_state = db.scalar(select(CardbaseImportState).order_by(CardbaseImportState.attempted_at.desc()).limit(1))
    if (
        _worker_scheduled or _import_lock.locked()
        or (latest is not None and latest.status == "running")
        or _has_recent_worker_activity(latest, latest_state)
    ):
        return {"status": "already_running", "job_id": latest.id if latest else None}

    payload = build_market_signals_payload(db, limit=15, days=90)
    signals = payload.get("signals") if isinstance(payload.get("signals"), list) else []
    if not signals:
        return {"status": "no_candidates", "candidate_count": 0, "refresh_limit": 10}

    selected_ids_list, upside_count, downside_count = _select_candidate_refresh_scope(db, signals)
    if not selected_ids_list:
        return {
            "status": "no_due_candidates",
            "candidate_count": len(signals),
            "refresh_limit": 10,
            "refresh_interval_days": 7,
        }

    owner_token = secrets.token_urlsafe(32)
    job = CardbaseImportJob(
        status="running",
        days=180,
        started_at=utc_now(),
        scope_ids=selected_ids_list,
    )
    db.add(job)
    db.flush()
    if not _acquire_cardbase_worker_lease(db, owner_token, job.id):
        db.rollback()
        return {"status": "already_running", "job_id": latest.id if latest else None}
    db.commit()
    db.refresh(job)
    _worker_scheduled = True
    background_tasks.add_task(
        _run_candidate_refresh, job.id, job.days, selected_ids_list, owner_token
    )
    return {
        "status": "started",
        "job_id": job.id,
        "days": job.days,
        "refreshing_printings": len(selected_ids_list),
        "upside_printings": upside_count,
        "downside_printings": downside_count,
        "refresh_interval_days": 7,
        "message": "Refreshing up to ten balanced high-impact candidates with recent Cardbase history.",
    }

