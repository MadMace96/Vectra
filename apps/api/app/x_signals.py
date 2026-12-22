"""Optional X public-post attention collector; dormant without X_BEARER_TOKEN."""
import os
import re
from datetime import datetime, timezone
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.card_intelligence import require_intelligence_token
from app.card_intelligence_models import CardCulturalSignal, CardOracleProfile, utc_now
from app.database import get_db

router = APIRouter(prefix="/api/v1/intelligence", tags=["card intelligence"])
X_SEARCH_URL = "https://api.x.com/2/tweets/search/recent"


def _contains_exact_phrase(text: str, phrase: str) -> bool:
    if not phrase.strip():
        return False
    return re.search(r"(?<![\\w-])" + re.escape(phrase.strip()) + r"(?![\\w-])", text, re.IGNORECASE) is not None


def is_relevant_post(card_name: str, text: str) -> bool:
    """Require an exact card-name mention plus explicit MTG context."""
    if not _contains_exact_phrase(text or "", card_name):
        return False
    return re.search(r"\\b(?:mtg|magic:? the gathering|commander|standard|modern|legacy|pioneer|pauper|edh)\\b", text or "", re.IGNORECASE) is not None


def _published_at(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _engagement(metrics: dict[str, Any]) -> int:
    return sum(max(0, int(metrics.get(key, 0) or 0)) for key in ("like_count", "reply_count", "retweet_count", "quote_count"))


async def collect_x_attention(db: Session, oracle_id: str, limit: int = 10) -> dict[str, Any]:
    bearer_token = os.getenv("X_BEARER_TOKEN")
    if not bearer_token:
        raise HTTPException(status_code=503, detail="X attention collection is not configured; set X_BEARER_TOKEN.")
    profile = db.get(CardOracleProfile, oracle_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Card gameplay profile not found.")

    query = f'"{profile.name}" (MTG OR "Magic: The Gathering" OR Commander OR EDH) -is:retweet lang:en'
    timeout = httpx.Timeout(15.0, connect=5.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.get(
            X_SEARCH_URL,
            headers={"Authorization": f"Bearer {bearer_token}"},
            params={
                "query": query,
                "max_results": max(10, min(limit, 25)),
                "sort_order": "recency",
                "post.fields": "created_at,public_metrics,author_id,lang",
            },
        )
        if response.status_code in (401, 403):
            raise HTTPException(status_code=502, detail="X API authorization failed; check developer app access and bearer token.")
        if response.status_code == 429:
            raise HTTPException(status_code=503, detail="X API rate or credit limit reached; collection was not completed.")
        if response.status_code >= 400:
            raise HTTPException(status_code=502, detail="X recent-post search request failed.")
        payload = response.json()

    candidates = [item for item in payload.get("data", []) if item.get("id") and is_relevant_post(profile.name, item.get("text", ""))]
    stored = 0
    updated = 0
    signals = []
    for item in candidates:
        post_id = str(item["id"])
        metrics = item.get("public_metrics") or {}
        text = str(item.get("text") or "")
        url = f"https://x.com/i/web/status/{post_id}"
        values = {
            "oracle_id": oracle_id, "scryfall_id": None, "source": "x",
            "source_item_id": post_id, "target_key": f"oracle:{oracle_id}",
            "source_url": url, "category": "social_attention",
            "theme_tags": ["x", "social-media", "attention"], "headline": text[:500],
            "published_at": _published_at(item.get("created_at")), "observed_at": utc_now(),
            "engagement_count": _engagement(metrics), "mention_count": 1,
            "sentiment": None, "evidence_confidence": 0.55,
            "metadata_json": {
                "author_id": str(item.get("author_id") or ""), "public_metrics": metrics,
                "query": query,
                "metric_semantics": "Public post engagement; not unique buyers, purchase intent, or sales.",
            },
        }
        row = db.scalar(select(CardCulturalSignal).where(
            CardCulturalSignal.source == "x",
            CardCulturalSignal.source_item_id == post_id,
            CardCulturalSignal.target_key == f"oracle:{oracle_id}",
        ))
        if row is None:
            db.add(CardCulturalSignal(**values))
            stored += 1
        else:
            for key, value in values.items():
                setattr(row, key, value)
            updated += 1
        signals.append({"post_id": post_id, "url": url, "engagement": values["engagement_count"], "published_at": values["published_at"].isoformat() if values["published_at"] else None})

    db.commit()
    return {
        "oracle_id": oracle_id, "card_name": profile.name,
        "matched_posts": len(candidates), "stored": stored, "updated": updated,
        "requested_limit": max(10, min(limit, 25)), "signals": signals,
        "next_token_available": bool((payload.get("meta") or {}).get("next_token")),
        "note": "X attention is a discovery/coverage proxy, not evidence of purchases. Recent Search covers only the last seven days.",
    }


@router.post("/x/collect/{oracle_id}", dependencies=[Depends(require_intelligence_token)])
async def collect_x_card_signals(
    oracle_id: str,
    limit: int = Query(default=10, ge=10, le=25),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return await collect_x_attention(db, oracle_id, limit)
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="X API request timed out.")
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail="Could not reach the X API.")
