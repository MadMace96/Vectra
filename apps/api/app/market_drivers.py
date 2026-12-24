"""Evidence ledger for the different reasons a Magic card is desirable.

This layer deliberately stores source observations separately. It does not
manufacture a universal desirability score until the inputs are measured and
validated against subsequent market outcomes.
"""
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, HttpUrl, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.competitive import require_competitive_token
from app.database import get_db
from app.market_driver_models import CardMarketDriverObservation

router = APIRouter(prefix="/api/v1/market-drivers", tags=["market demand drivers"])
DIMENSIONS = {"play", "collector", "fandom", "scarcity", "availability", "catalyst", "market_behavior"}


class DriverObservationIn(BaseModel):
    oracle_id: str | None = Field(default=None, max_length=36)
    scryfall_id: str | None = Field(default=None, max_length=36)
    card_name: str = Field(min_length=1, max_length=300)
    dimension: str
    signal_type: str = Field(min_length=1, max_length=80)
    provider: str = Field(min_length=1, max_length=80)
    provider_observation_id: str = Field(min_length=1, max_length=180)
    observed_at: datetime
    metric_name: str = Field(min_length=1, max_length=100)
    metric_value: float | None = None
    metric_unit: str | None = Field(default=None, max_length=40)
    normalized_score: float | None = Field(default=None, ge=-1, le=1)
    confidence: float | None = Field(default=None, ge=0, le=1)
    source_url: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def require_card_identity(self):
        if not self.oracle_id and not self.scryfall_id:
            raise ValueError("Provide oracle_id or scryfall_id to identify the card.")
        return self


class AdoptionSnapshotIn(BaseModel):
    """A source-specific snapshot of distinct-deck inclusion over a fixed window."""
    oracle_id: str = Field(min_length=1, max_length=36)
    scryfall_id: str | None = Field(default=None, max_length=36)
    card_name: str = Field(min_length=1, max_length=300)
    set_code: str | None = Field(default=None, max_length=20)
    collector_number: str | None = Field(default=None, max_length=40)
    finish: str | None = Field(default=None, max_length=20)
    provider: str = Field(min_length=1, max_length=80)
    provider_observation_id: str = Field(min_length=1, max_length=180)
    observed_at: datetime
    window_days: int = Field(ge=7, le=90)
    distinct_deck_count: int = Field(ge=0)
    sampled_deck_count: int = Field(gt=0)
    independent_builder_count: int = Field(ge=1)
    sampling_method: str = Field(min_length=1, max_length=100)
    source_url: HttpUrl
    image_uri: HttpUrl | None = None

    @model_validator(mode="after")
    def validate_sample(self):
        if self.distinct_deck_count > self.sampled_deck_count:
            raise ValueError("distinct_deck_count cannot exceed sampled_deck_count.")
        if self.independent_builder_count > self.distinct_deck_count:
            raise ValueError("independent_builder_count cannot exceed distinct_deck_count.")
        return self


@router.post("/adoption-snapshots", dependencies=[Depends(require_competitive_token)])
def record_adoption_snapshot(payload: AdoptionSnapshotIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Persist a comparable deck-adoption sample without treating card copies as adoption."""
    inclusion_pct = round(payload.distinct_deck_count / payload.sampled_deck_count * 100, 6)
    observation = DriverObservationIn(
        oracle_id=payload.oracle_id,
        scryfall_id=payload.scryfall_id,
        card_name=payload.card_name,
        dimension="play",
        signal_type="deck_adoption_snapshot",
        provider=payload.provider,
        provider_observation_id=payload.provider_observation_id,
        observed_at=payload.observed_at,
        metric_name="deck_inclusion_pct",
        metric_value=inclusion_pct,
        metric_unit="percent",
        source_url=str(payload.source_url),
        metadata={
            "snapshot_version": "deck-adoption-v1",
            "set_code": payload.set_code,
            "collector_number": payload.collector_number,
            "finish": payload.finish,
            "distinct_deck_count": payload.distinct_deck_count,
            "sampled_deck_count": payload.sampled_deck_count,
            "independent_builder_count": payload.independent_builder_count,
            "window_days": payload.window_days,
            "sampling_method": payload.sampling_method,
            "image_uri": str(payload.image_uri) if payload.image_uri else None,
        },
    )
    result = record_driver_observation(observation, db)
    return {
        **result,
        "metric_name": "deck_inclusion_pct",
        "metric_value": inclusion_pct,
        "window_days": payload.window_days,
        "distinct_deck_count": payload.distinct_deck_count,
        "sampled_deck_count": payload.sampled_deck_count,
        "independent_builder_count": payload.independent_builder_count,
        "note": "This is a deck-inclusion rate, not card-copy count, tournament win rate, or proof of future price movement.",
    }


@router.post("/observations", dependencies=[Depends(require_competitive_token)])
def record_driver_observation(payload: DriverObservationIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Record one source-backed market-driver observation idempotently."""
    if payload.dimension not in DIMENSIONS:
        raise HTTPException(status_code=422, detail=f"dimension must be one of: {', '.join(sorted(DIMENSIONS))}")
    if not payload.oracle_id and not payload.scryfall_id:
        raise HTTPException(status_code=422, detail="Provide oracle_id or scryfall_id to identify the card.")
    observed_at = payload.observed_at
    if observed_at.tzinfo is None:
        raise HTTPException(status_code=422, detail="observed_at must include a timezone.")
    if observed_at.astimezone(timezone.utc).timestamp() > datetime.now(timezone.utc).timestamp() + 300:
        raise HTTPException(status_code=422, detail="observed_at cannot be in the future.")
    row = db.scalar(select(CardMarketDriverObservation).where(
        CardMarketDriverObservation.provider == payload.provider,
        CardMarketDriverObservation.provider_observation_id == payload.provider_observation_id,
    ))
    values = payload.model_dump(exclude={"metadata"})
    values["metadata_json"] = payload.metadata
    values["retrieved_at"] = datetime.now(timezone.utc)
    if row is None:
        row = CardMarketDriverObservation(**values)
        db.add(row)
    else:
        for key, value in values.items():
            setattr(row, key, value)
    db.commit()
    return {"status": "recorded", "observation_id": row.id, "dimension": row.dimension}


def summarize_adoption_trends(rows: list[CardMarketDriverObservation]) -> list[dict[str, Any]]:
    """Compare like-for-like provider snapshots separated by one full sample window."""
    grouped: dict[tuple[str, int, str], list[CardMarketDriverObservation]] = {}
    for row in rows:
        if row.dimension != "play" or row.signal_type != "deck_adoption_snapshot":
            continue
        metadata = row.metadata_json or {}
        try:
            window_days = int(metadata.get("window_days"))
        except (TypeError, ValueError):
            continue
        method = str(metadata.get("sampling_method") or "").strip()
        if not 7 <= window_days <= 90 or not method:
            continue
        grouped.setdefault((row.provider, window_days, method), []).append(row)

    trends: list[dict[str, Any]] = []
    for (provider, window_days, method), observations in grouped.items():
        observations.sort(key=lambda row: row.observed_at)
        current = observations[-1]
        cutoff = current.observed_at - timedelta(days=window_days)
        prior_candidates = [row for row in observations if row.observed_at <= cutoff]
        prior = prior_candidates[-1] if prior_candidates else None
        current_meta = current.metadata_json or {}
        current_rate = float(current.metric_value) if current.metric_value is not None else None
        current_builders = int(current_meta.get("independent_builder_count") or 0)
        trend = {
            "provider": provider,
            "window_days": window_days,
            "sampling_method": method,
            "current_observed_at": current.observed_at.isoformat(),
            "current_inclusion_pct": current_rate,
            "current_distinct_decks": int(current_meta.get("distinct_deck_count") or 0),
            "current_sampled_decks": int(current_meta.get("sampled_deck_count") or 0),
            "current_independent_builders": current_builders,
            "prior_observed_at": None,
            "prior_inclusion_pct": None,
            "prior_distinct_decks": None,
            "prior_sampled_decks": None,
            "prior_independent_builders": None,
            "growth_pct": None,
            "status": "building_history",
        }
        if prior is not None:
            prior_meta = prior.metadata_json or {}
            prior_rate = float(prior.metric_value) if prior.metric_value is not None else None
            prior_builders = int(prior_meta.get("independent_builder_count") or 0)
            trend.update({
                "prior_observed_at": prior.observed_at.isoformat(),
                "prior_inclusion_pct": prior_rate,
                "prior_distinct_decks": int(prior_meta.get("distinct_deck_count") or 0),
                "prior_sampled_decks": int(prior_meta.get("sampled_deck_count") or 0),
                "prior_independent_builders": prior_builders,
            })
            valid = (
                current_rate is not None and prior_rate is not None
                and current_builders >= 3 and prior_builders >= 3
                and int(current_meta.get("sampled_deck_count") or 0) >= int(current_meta.get("distinct_deck_count") or 0)
                and int(prior_meta.get("sampled_deck_count") or 0) >= int(prior_meta.get("distinct_deck_count") or 0)
                and current_rate >= 0 and prior_rate >= 0
            )
            if valid and prior_rate > 0:
                growth = round((current_rate / prior_rate - 1) * 100, 1)
                trend["growth_pct"] = growth
                trend["status"] = "accelerating" if growth >= 20 else "declining" if growth <= -20 else "flat_or_early"
            elif valid and prior_rate == 0 and current_rate > 0:
                trend["status"] = "newly_observed"
            elif not valid:
                trend["status"] = "insufficient_sample_quality"
        trends.append(trend)
    return sorted(trends, key=lambda item: (item["status"] in {"accelerating", "newly_observed"}, item["growth_pct"] or 0), reverse=True)


@router.get("/adoption-trends")
def market_adoption_trends(
    days: int = 180,
    limit: int = 50,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return market-wide provider adoption trends; no collection ownership filter."""
    if not 30 <= days <= 365 or not 1 <= limit <= 100:
        raise HTTPException(status_code=422, detail="days must be 30–365 and limit must be 1–100.")
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    rows = db.scalars(
        select(CardMarketDriverObservation)
        .where(
            CardMarketDriverObservation.dimension == "play",
            CardMarketDriverObservation.signal_type == "deck_adoption_snapshot",
            CardMarketDriverObservation.observed_at >= cutoff,
        )
        .order_by(CardMarketDriverObservation.observed_at.desc())
        .limit(5000)
    ).all()
    grouped: dict[str, list[CardMarketDriverObservation]] = {}
    for row in rows:
        if row.oracle_id:
            grouped.setdefault(row.oracle_id, []).append(row)

    cards: list[dict[str, Any]] = []
    for oracle_id, observations in grouped.items():
        trends = summarize_adoption_trends(observations)
        latest = max(observations, key=lambda item: item.observed_at)
        cards.append({
            "oracle_id": oracle_id,
            "card_name": latest.card_name,
            "scryfall_id": latest.scryfall_id,
            "set_code": (latest.metadata_json or {}).get("set_code"),
            "collector_number": (latest.metadata_json or {}).get("collector_number"),
            "finish": (latest.metadata_json or {}).get("finish"),
            "image_uri": (latest.metadata_json or {}).get("image_uri"),
            "latest_observed_at": latest.observed_at.isoformat(),
            "providers": trends,
            "best_growth_pct": max(
                (trend["growth_pct"] for trend in trends if trend["growth_pct"] is not None),
                default=None,
            ),
        })
    cards.sort(
        key=lambda item: (
            item["best_growth_pct"] is not None,
            item["best_growth_pct"] if item["best_growth_pct"] is not None else -1,
        ),
        reverse=True,
    )
    return {
        "lookback_days": days,
        "cards": cards[:limit],
        "cards_with_adoption_evidence": len(cards),
        "observations_considered": len(rows),
        "market_wide": True,
        "note": "Adoption trends are provider-specific inclusion-rate changes. They are not price forecasts, sales velocity, or proof of liquidity. Cards without a full comparable prior window remain in building_history.",
    }


@router.get("/cards/{oracle_id}")
def card_market_drivers(
    oracle_id: str,
    days: int = 180,
    limit: int = 100,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Inspect recent independent demand and supply evidence for an Oracle card."""
    if not 1 <= days <= 730 or not 1 <= limit <= 500:
        raise HTTPException(status_code=422, detail="days must be 1–730 and limit must be 1–500.")
    from datetime import timedelta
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
    grouped: dict[str, int] = {}
    for row in rows:
        grouped[row.dimension] = grouped.get(row.dimension, 0) + 1
    return {
        "oracle_id": oracle_id,
        "lookback_days": days,
        "observation_count": len(rows),
        "evidence_by_dimension": grouped,
        "adoption_trends": summarize_adoption_trends(rows),
        "observations": [{
            "card_name": row.card_name,
            "dimension": row.dimension,
            "signal_type": row.signal_type,
            "provider": row.provider,
            "observed_at": row.observed_at.isoformat(),
            "retrieved_at": row.retrieved_at.isoformat(),
            "metric_name": row.metric_name,
            "metric_value": float(row.metric_value) if row.metric_value is not None else None,
            "metric_unit": row.metric_unit,
            "normalized_score": float(row.normalized_score) if row.normalized_score is not None else None,
            "confidence": float(row.confidence) if row.confidence is not None else None,
            "source_url": row.source_url,
            "metadata": row.metadata_json,
        } for row in rows],
        "methodology": "Independent source observations are returned without blending unlike metrics. A normalized score, when supplied by a provider adapter, must be documented and bounded from -1 to +1. No composite desirability or price forecast is inferred from unvalidated evidence.",
    }
