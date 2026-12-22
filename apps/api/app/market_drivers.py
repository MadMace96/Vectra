"""Timestamped market-driver evidence and transparent card-level retrieval.

Observations are stored independently by dimension. This module does not turn
unvalidated inputs into a composite valuation or forecast.
"""
from datetime import datetime, timedelta, timezone
import math
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.market_driver_models import CardMarketDriverObservation, utc_now

router = APIRouter(prefix="/api/v1/intelligence", tags=["market drivers"])
VALID_DIMENSIONS = {"play", "collector", "fandom", "scarcity", "liquidity", "catalyst"}


class DriverObservationIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    oracle_id: str | None = Field(default=None, min_length=1, max_length=36)
    scryfall_id: str | None = Field(default=None, min_length=1, max_length=36)
    card_name: str = Field(min_length=1, max_length=300)
    dimension: str = Field(min_length=2, max_length=40)
    signal_type: str = Field(min_length=2, max_length=80)
    provider: str = Field(min_length=2, max_length=80)
    provider_observation_id: str = Field(min_length=1, max_length=180)
    observed_at: datetime
    metric_name: str = Field(min_length=2, max_length=80)
    metric_value: float
    metric_unit: str = Field(min_length=1, max_length=40)
    normalized_score: float | None = Field(default=None, ge=0, le=1)
    confidence: float = Field(default=0.5, ge=0, le=1)
    source_url: HttpUrl
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_observation(self):
        if not self.oracle_id and not self.scryfall_id:
            raise ValueError("An Oracle ID or exact Scryfall printing ID is required.")
        if self.dimension not in VALID_DIMENSIONS:
            raise ValueError(f"dimension must be one of: {', '.join(sorted(VALID_DIMENSIONS))}.")
        if not math.isfinite(self.metric_value):
            raise ValueError("metric_value must be finite.")
        if not str(self.source_url).startswith("https://"):
            raise ValueError("source_url must use HTTPS.")
        return self


def record_driver_observation(payload: DriverObservationIn, db: Session) -> dict[str, Any]:
    """Idempotently upsert one provider observation for a card or exact printing."""
    target_key = f"printing:{payload.scryfall_id}" if payload.scryfall_id else f"oracle:{payload.oracle_id}"
    row = db.scalar(select(CardMarketDriverObservation).where(
        CardMarketDriverObservation.provider == payload.provider,
        CardMarketDriverObservation.provider_observation_id == payload.provider_observation_id,
        CardMarketDriverObservation.target_key == target_key,
    ))
    values = {
        "oracle_id": payload.oracle_id,
        "scryfall_id": payload.scryfall_id,
        "target_key": target_key,
        "card_name": payload.card_name,
        "dimension": payload.dimension,
        "signal_type": payload.signal_type,
        "provider": payload.provider,
        "provider_observation_id": payload.provider_observation_id,
        "observed_at": payload.observed_at,
        "retrieved_at": utc_now(),
        "metric_name": payload.metric_name,
        "metric_value": payload.metric_value,
        "metric_unit": payload.metric_unit,
        "normalized_score": payload.normalized_score,
        "confidence": payload.confidence,
        "source_url": str(payload.source_url),
        "metadata_json": payload.metadata,
    }
    if row is None:
        row = CardMarketDriverObservation(**values)
        db.add(row)
    else:
        for key, value in values.items():
            setattr(row, key, value)
    db.commit()
    db.refresh(row)
    return {"status": "recorded", "observation_id": row.id, "dimension": row.dimension, "target_key": row.target_key}


def card_market_drivers(oracle_id: str, days: int, limit: int, db: Session) -> dict[str, Any]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    rows = db.scalars(
        select(CardMarketDriverObservation)
        .where(
            CardMarketDriverObservation.oracle_id == oracle_id,
            CardMarketDriverObservation.observed_at >= cutoff,
        )
        .order_by(CardMarketDriverObservation.observed_at.desc())
        .limit(limit)
    ).all()
    counts: dict[str, int] = {}
    for row in rows:
        counts[row.dimension] = counts.get(row.dimension, 0) + 1
    return {
        "oracle_id": oracle_id,
        "lookback_days": days,
        "observation_count": len(rows),
        "evidence_by_dimension": counts,
        "observations": [{
            "card_name": row.card_name,
            "scryfall_id": row.scryfall_id,
            "dimension": row.dimension,
            "signal_type": row.signal_type,
            "provider": row.provider,
            "provider_observation_id": row.provider_observation_id,
            "observed_at": row.observed_at.isoformat(),
            "retrieved_at": row.retrieved_at.isoformat(),
            "metric_name": row.metric_name,
            "metric_value": float(row.metric_value),
            "metric_unit": row.metric_unit,
            "normalized_score": float(row.normalized_score) if row.normalized_score is not None else None,
            "confidence": float(row.confidence),
            "source_url": row.source_url,
            "metadata": row.metadata_json,
        } for row in rows],
        "methodology": "Evidence remains separated by dimension. Normalized scores are provider/adapter supplied, not MERX valuations or probabilities. Missing dimensions are unknown, not zero.",
    }


@router.get("/cards/{oracle_id}/drivers")
def get_card_market_drivers(
    oracle_id: str,
    days: int = Query(default=180, ge=1, le=730),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return card_market_drivers(oracle_id, days, limit, db)
