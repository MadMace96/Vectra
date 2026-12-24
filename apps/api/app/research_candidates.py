"""Market-wide research candidate ingestion, scoring and retrieval.

Research candidates are evidence-backed leads. They are never silently promoted
to calibrated forecasts or confirmed movers.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, HttpUrl, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.market import require_ingestion_token
from app.market_driver_models import CardMarketDriverObservation
from app.models import NewsEvent, TrackedPrinting
from app.research_models import MarketResearchCandidate, utc_now

router = APIRouter(prefix="/api/v1/market/research-candidates", tags=["market research"])


class EvidenceIn(BaseModel):
    provider: str = Field(min_length=1, max_length=80)
    observation_id: str = Field(min_length=1, max_length=180)
    observed_at: datetime
    metric_name: str = Field(min_length=1, max_length=100)
    metric_value: float | None = None
    metric_unit: str | None = Field(default=None, max_length=40)
    source_url: HttpUrl | None = None
    note: str | None = None


class CandidateIn(BaseModel):
    scryfall_id: str | None = Field(default=None, max_length=36)
    oracle_id: str | None = Field(default=None, max_length=36)
    card_name: str = Field(min_length=1, max_length=300)
    set_code: str | None = Field(default=None, max_length=20)
    collector_number: str | None = Field(default=None, max_length=40)
    finish: str | None = Field(default=None, max_length=20)
    market_segment: str = "ordinary"
    direction: str
    current_price: float | None = Field(default=None, gt=0)
    previous_price: float | None = Field(default=None, gt=0)
    price_metric: str | None = Field(default=None, max_length=80)
    price_as_of: datetime | None = None
    catalyst: str = ""
    thesis: str = ""
    risk_notes: str = ""
    evidence: list[EvidenceIn] = Field(min_length=1, max_length=30)
    is_provisional: bool = True
    expires_at: datetime | None = None

    @model_validator(mode="after")
    def validate_identity_and_market(self):
        if not self.scryfall_id and not self.oracle_id:
            raise ValueError("Provide an exact Scryfall printing ID or Oracle ID.")
        if self.direction not in {"upside", "downside", "watch"}:
            raise ValueError("direction must be upside, downside, or watch.")
        if self.market_segment not in {"ordinary", "collector"}:
            raise ValueError("market_segment must be ordinary or collector.")
        if self.current_price is not None and not self.price_metric:
            raise ValueError("price_metric is required when a price is supplied.")
        if self.price_as_of and self.price_as_of.tzinfo is None:
            raise ValueError("price_as_of must include a timezone.")
        if any(item.observed_at.tzinfo is None for item in self.evidence):
            raise ValueError("Every evidence observed_at must include a timezone.")
        return self


def score_candidate(payload: CandidateIn) -> tuple[float, float, list[str]]:
    """Transparent evidence score; it is not a probability of price movement."""
    flags: list[str] = []
    providers = {item.provider.strip().lower() for item in payload.evidence}
    dimensions = {item.metric_name.strip().lower() for item in payload.evidence}
    recency = max(item.observed_at for item in payload.evidence)
    age_days = max(0.0, (utc_now() - recency.astimezone(timezone.utc)).total_seconds() / 86400)
    source_score = min(30.0, len(providers) * 10.0)
    catalyst_score = 20.0 if payload.catalyst.strip() else 0.0
    thesis_score = 10.0 if payload.thesis.strip() else 0.0
    diversity_score = min(20.0, len(dimensions) * 5.0)
    price_score = 10.0 if payload.current_price is not None and payload.price_metric else 0.0
    recency_score = max(0.0, 10.0 - age_days)
    if len(providers) < 2:
        flags.append("single_source")
    if payload.current_price is None:
        flags.append("price_not_verified")
    if payload.is_provisional:
        flags.append("provisional_research")
    if age_days > 7:
        flags.append("stale_evidence")
    score = round(source_score + catalyst_score + thesis_score + diversity_score + price_score + recency_score, 3)
    # Confidence is explicitly a coverage heuristic, not a calibrated probability.
    confidence = round(min(85.0, max(5.0, score * 0.85)), 2)
    if len(providers) < 2 or payload.current_price is None or age_days > 7:
        confidence = min(confidence, 45.0)
    return score, confidence, flags


def candidate_key(payload: CandidateIn) -> str:
    printing = payload.scryfall_id or "oracle:" + str(payload.oracle_id)
    finish = (payload.finish or "unspecified").lower()
    return f"{printing}:{finish}:{payload.direction}:{payload.market_segment}"[:180]


def upsert_candidate(payload: CandidateIn, db: Session) -> MarketResearchCandidate:
    score, confidence, flags = score_candidate(payload)
    key = candidate_key(payload)
    row = db.scalar(select(MarketResearchCandidate).where(MarketResearchCandidate.candidate_key == key))
    now = utc_now()
    latest_evidence = max(payload.evidence, key=lambda item: item.observed_at)
    evidence_json = [item.model_dump(mode="json") for item in payload.evidence]
    values = {
        "scryfall_id": payload.scryfall_id,
        "oracle_id": payload.oracle_id,
        "card_name": payload.card_name,
        "set_code": payload.set_code,
        "collector_number": payload.collector_number,
        "finish": payload.finish,
        "market_segment": payload.market_segment,
        "direction": payload.direction,
        "status": "research",
        "score": score,
        "confidence": confidence,
        "current_price": Decimal(str(payload.current_price)) if payload.current_price is not None else None,
        "previous_price": Decimal(str(payload.previous_price)) if payload.previous_price is not None else None,
        "price_metric": payload.price_metric,
        "price_as_of": payload.price_as_of,
        "catalyst": payload.catalyst,
        "thesis": payload.thesis,
        "risk_notes": payload.risk_notes,
        "evidence": evidence_json,
        "quality_flags": flags,
        "source_provider": latest_evidence.provider,
        "source_observation_id": latest_evidence.observation_id,
        "source_url": str(latest_evidence.source_url) if latest_evidence.source_url else None,
        "is_provisional": payload.is_provisional,
        "last_evaluated_at": now,
        "expires_at": payload.expires_at,
        "updated_at": now,
    }
    if row is None:
        row = MarketResearchCandidate(
            candidate_key=key,
            first_seen_at=now,
            created_at=now,
            **values,
        )
        db.add(row)
    else:
        for field, value in values.items():
            setattr(row, field, value)
    return row


@router.post("", dependencies=[Depends(require_ingestion_token)])
def ingest_research_candidate(payload: CandidateIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Idempotently ingest one source-backed candidate from a research adapter."""
    if payload.scryfall_id:
        if db.get(TrackedPrinting, payload.scryfall_id) is None:
            raise HTTPException(status_code=422, detail="scryfall_id must refer to a known exact printing.")
    row = upsert_candidate(payload, db)
    db.commit()
    return {
        "status": "recorded",
        "candidate_id": row.id,
        "candidate_key": row.candidate_key,
        "research_score": float(row.score),
        "confidence_heuristic": float(row.confidence),
        "quality_flags": row.quality_flags,
        "classification": "research_candidate",
    }


@router.post("/refresh-from-drivers", dependencies=[Depends(require_ingestion_token)])
def refresh_from_market_drivers(
    days: int = Query(default=30, ge=7, le=180),
    limit: int = Query(default=500, ge=1, le=2000),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Turn existing market-driver observations into research leads, without forecasting."""
    cutoff = utc_now() - timedelta(days=days)
    observations = db.scalars(
        select(CardMarketDriverObservation)
        .where(CardMarketDriverObservation.observed_at >= cutoff)
        .order_by(CardMarketDriverObservation.observed_at.desc())
        .limit(limit)
    ).all()
    grouped: dict[str, list[CardMarketDriverObservation]] = {}
    for obs in observations:
        identity = obs.scryfall_id or (f"oracle:{obs.oracle_id}" if obs.oracle_id else "")
        if identity:
            grouped.setdefault(identity, []).append(obs)
    created = 0
    for identity, rows in grouped.items():
        rows.sort(key=lambda item: item.observed_at, reverse=True)
        latest = rows[0]
        evidence = [
            EvidenceIn(
                provider=row.provider,
                observation_id=row.provider_observation_id,
                observed_at=row.observed_at,
                metric_name=row.metric_name,
                metric_value=float(row.metric_value) if row.metric_value is not None else None,
                metric_unit=row.metric_unit,
                source_url=row.source_url,
            )
            for row in rows[:20]
        ]
        dimensions = {row.dimension for row in rows}
        catalyst = "; ".join(dict.fromkeys(
            f"{row.signal_type.replace('_', ' ')} ({row.provider})"
            for row in rows if row.dimension == "catalyst"
        ))
        thesis = "Observed market evidence across: " + ", ".join(sorted(dimensions))
        directional_scores = [float(row.normalized_score) for row in rows if row.normalized_score is not None]
        mean_directional_score = sum(directional_scores) / len(directional_scores) if directional_scores else 0.0
        # Adoption, attention and catalyst presence alone are not proof of
        # positive price direction. Keep unscored evidence in the watch lane.
        direction = "upside" if mean_directional_score >= 0.15 else "downside" if mean_directional_score <= -0.15 else "watch"
        payload = CandidateIn(
            scryfall_id=latest.scryfall_id,
            oracle_id=latest.oracle_id,
            card_name=latest.card_name,
            direction=direction,
            catalyst=catalyst,
            thesis=thesis,
            evidence=evidence,
            is_provisional=True,
        )
        upsert_candidate(payload, db)
        created += 1
    db.commit()
    return {
        "status": "completed",
        "observations_read": len(observations),
        "distinct_candidates_refreshed": created,
        "candidates": len(grouped),
        "classification": "research_only",
        "note": "This refresh uses existing evidence observations only. It does not infer a price forecast, and it cannot create candidates when no market-driver observations have been ingested.",
    }


@router.get("")
def list_research_candidates(
    direction: str | None = Query(default=None, pattern="^(upside|downside|watch)$"),
    segment: str | None = Query(default=None, pattern="^(ordinary|collector)$"),
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    query = select(MarketResearchCandidate).where(MarketResearchCandidate.status == "research")
    if direction:
        query = query.where(MarketResearchCandidate.direction == direction)
    if segment:
        query = query.where(MarketResearchCandidate.market_segment == segment)
    rows = db.scalars(query.order_by(MarketResearchCandidate.score.desc(), MarketResearchCandidate.last_evaluated_at.desc()).limit(limit)).all()
    return {
        "classification": "research_candidates_not_forecasts",
        "count": len(rows),
        "candidates": [{
            "id": row.id,
            "name": row.card_name,
            "printing_id": row.scryfall_id,
            "oracle_id": row.oracle_id,
            "set_code": row.set_code,
            "collector_number": row.collector_number,
            "price_finish": row.finish,
            "market_segment": row.market_segment,
            "opportunity_direction": row.direction,
            "status": "research",
            "research_score": float(row.score),
            "confidence_pct": float(row.confidence) if row.confidence is not None else None,
            "latest_price": float(row.current_price) if row.current_price is not None else None,
            "previous_price": float(row.previous_price) if row.previous_price is not None else None,
            "price_metric": row.price_metric,
            "price_as_of": row.price_as_of.isoformat() if row.price_as_of else None,
            "catalyst": row.catalyst,
            "drivers": [row.thesis] if row.thesis else [],
            "risk_notes": row.risk_notes,
            "evidence": row.evidence,
            "quality_flags": row.quality_flags,
            "is_provisional": row.is_provisional,
            "source_provider": row.source_provider,
            "source_url": row.source_url,
            "last_evaluated_at": row.last_evaluated_at.isoformat(),
        } for row in rows],
        "note": "Research leads are evidence-backed watch candidates. Price ranges and 30-day projections are intentionally absent until a separate forecast model validates sufficient same-printing price history.",
    }


@router.post("/refresh-from-news", dependencies=[Depends(require_ingestion_token)])
def refresh_from_market_news(
    days: int = Query(default=30, ge=1, le=180),
    limit: int = Query(default=500, ge=1, le=2000),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Convert archived first-seen news matches into neutral research leads."""
    cutoff = utc_now() - timedelta(days=days)
    events = db.scalars(
        select(NewsEvent)
        .where(NewsEvent.first_seen_at >= cutoff)
        .order_by(NewsEvent.first_seen_at.desc())
        .limit(limit)
    ).all()
    grouped: dict[str, list[tuple[NewsEvent, TrackedPrinting]]] = {}
    skipped = 0
    for event in events:
        matches = event.matched_printings if isinstance(event.matched_printings, list) else []
        for match in matches:
            if not isinstance(match, dict):
                continue
            printing_id = str(match.get("scryfall_id") or "").strip()
            printing = db.get(TrackedPrinting, printing_id) if printing_id else None
            if printing is None:
                skipped += 1
                continue
            grouped.setdefault(printing_id, []).append((event, printing))
    refreshed = 0
    for printing_id, matches in grouped.items():
        printing = matches[0][1]
        evidence = [
            EvidenceIn(
                provider=event.source,
                observation_id=event.url_hash,
                observed_at=event.first_seen_at,
                metric_name="news_catalyst:" + str(event.category),
                source_url=event.url,
                note="First-seen news mention; this is a research lead, not proof of price causation.",
            )
            for event, _ in matches[:30]
        ]
        titles = list(dict.fromkeys(event.title for event, _ in matches))
        summaries = list(dict.fromkeys(event.summary for event, _ in matches if event.summary))
        latest_seen = max(event.first_seen_at for event, _ in matches)
        payload = CandidateIn(
            scryfall_id=printing.scryfall_id,
            card_name=printing.name,
            set_code=printing.set_code,
            collector_number=printing.collector_number,
            direction="watch",
            catalyst="; ".join(titles[:5]),
            thesis=" ".join(summaries[:3]),
            evidence=evidence,
            is_provisional=True,
            expires_at=latest_seen + timedelta(days=45),
        )
        upsert_candidate(payload, db)
        refreshed += 1
    db.commit()
    return {
        "status": "completed",
        "news_events_read": len(events),
        "printing_candidates_refreshed": refreshed,
        "unresolved_printing_matches": skipped,
        "classification": "neutral_research_leads",
        "note": "Only first-seen time is used for prospective evidence timing. A news mention alone never assigns upside/downside or proves price impact.",
    }
