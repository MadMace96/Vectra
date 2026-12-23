"""Optional YouTube creator-attention collector.

This adapter is dormant unless YOUTUBE_API_KEY is configured. It records
source-attributed attention observations; views and reactions are not purchase
intent and are never converted into a demand score here.
"""
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.card_intelligence import require_intelligence_token
from app.card_intelligence_models import CardCulturalSignal, CardOracleProfile, utc_now
from app.database import get_db

router = APIRouter(prefix="/api/v1/intelligence", tags=["card intelligence"])
YOUTUBE_API = "https://www.googleapis.com/youtube/v3"


def _contains_exact_phrase(text: str, phrase: str) -> bool:
    if not phrase.strip():
        return False
    return re.search(r"(?<![\w-])" + re.escape(phrase.strip()) + r"(?![\w-])", text, re.IGNORECASE) is not None


def is_relevant_video(card_name: str, title: str, description: str) -> bool:
    """Require exact card-name evidence and explicit MTG context to reduce homonyms."""
    combined = f"{title or ''} {description or ''}"
    if not _contains_exact_phrase(combined, card_name):
        return False
    return re.search(
        r"\b(?:mtg|magic:? the gathering|commander|standard|modern|legacy|pioneer|pauper|edh)\b",
        combined,
        re.IGNORECASE,
    ) is not None


def _published_at(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


async def collect_youtube_attention(db: Session, oracle_id: str, days: int = 30) -> dict[str, Any]:
    api_key = os.getenv("YOUTUBE_API_KEY")
    if not api_key:
        raise HTTPException(status_code=503, detail="YouTube attention collection is not configured; set YOUTUBE_API_KEY.")
    profile = db.get(CardOracleProfile, oracle_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Card gameplay profile not found.")
    published_after = (utc_now() - timedelta(days=days)).isoformat().replace("+00:00", "Z")
    timeout = httpx.Timeout(15.0, connect=5.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        search_response = await client.get(
            f"{YOUTUBE_API}/search",
            params={
                "key": api_key,
                "part": "snippet",
                "q": f'"{profile.name}" MTG',
                "type": "video",
                "maxResults": 10,
                "order": "date",
                "publishedAfter": published_after,
                "relevanceLanguage": "en",
            },
        )
        if search_response.status_code >= 400:
            raise HTTPException(status_code=502, detail="YouTube search request failed.")
        search_data = search_response.json()
        candidates = []
        for item in search_data.get("items", []):
            video_id = (item.get("id") or {}).get("videoId")
            snippet = item.get("snippet") or {}
            if video_id and is_relevant_video(profile.name, snippet.get("title", ""), snippet.get("description", "")):
                candidates.append((video_id, snippet))
        if not candidates:
            return {"oracle_id": oracle_id, "card_name": profile.name, "matched_videos": 0, "stored": 0, "signals": []}
        ids = [video_id for video_id, _ in candidates]
        stats_response = await client.get(
            f"{YOUTUBE_API}/videos",
            params={"key": api_key, "part": "statistics", "id": ",".join(ids)},
        )
        if stats_response.status_code >= 400:
            raise HTTPException(status_code=502, detail="YouTube video statistics request failed.")
        stats_by_id = {
            item.get("id"): item.get("statistics") or {}
            for item in stats_response.json().get("items", [])
        }

    stored = 0
    signals = []
    for video_id, snippet in candidates:
        stats = stats_by_id.get(video_id, {})
        try:
            views = int(stats.get("viewCount", 0))
            likes = int(stats.get("likeCount", 0))
            comments = int(stats.get("commentCount", 0))
        except (TypeError, ValueError):
            views, likes, comments = 0, 0, 0
        url = f"https://www.youtube.com/watch?v={video_id}"
        row = db.scalar(select(CardCulturalSignal).where(
            CardCulturalSignal.source == "youtube",
            CardCulturalSignal.source_item_id == video_id,
            CardCulturalSignal.target_key == f"oracle:{oracle_id}",
        ))
        values = {
            "oracle_id": oracle_id,
            "scryfall_id": None,
            "source": "youtube",
            "source_item_id": video_id,
            "target_key": f"oracle:{oracle_id}",
            "source_url": url,
            "category": "creator_attention",
            "theme_tags": ["youtube", "creator-content", "attention"],
            "headline": str(snippet.get("title") or profile.name)[:500],
            "published_at": _published_at(snippet.get("publishedAt")),
            "observed_at": utc_now(),
            "engagement_count": likes + comments,
            "mention_count": 1,
            "sentiment": None,
            "evidence_confidence": 0.55,
            "metadata_json": {
                "channel_id": (snippet.get("channelId") or ""),
                "channel_title": (snippet.get("channelTitle") or "")[:180],
                "view_count": views,
                "like_count": likes,
                "comment_count": comments,
                "query": f'"{profile.name}" MTG',
                "metric_semantics": "Public video attention metrics; not purchase intent or unique demand.",
            },
        }
        if row is None:
            db.add(CardCulturalSignal(**values))
            stored += 1
        else:
            for key, value in values.items():
                setattr(row, key, value)
        signals.append({"video_id": video_id, "title": values["headline"], "views": views, "likes": likes, "comments": comments})
    db.commit()
    return {
        "oracle_id": oracle_id,
        "card_name": profile.name,
        "matched_videos": len(candidates),
        "stored": stored,
        "updated": len(candidates) - stored,
        "signals": signals,
        "note": "YouTube attention is a discovery/coverage proxy, not evidence that viewers bought or intend to buy this card.",
    }




def select_youtube_market_candidates(payload: dict[str, Any], limit: int = 10) -> list[dict[str, Any]]:
    """Allocate a small daily YouTube search budget across market segments."""
    limit = max(1, min(int(limit), 15))
    groups = payload.get("opportunity_groups") or {}
    ordinary = list(groups.get("breakout") or []) + list(groups.get("breakout_provisional") or [])
    ordinary.sort(key=lambda item: (bool(item.get("breakout_early_attention")), float(item.get("breakout_attention_score") or 0), float(item.get("breakout_potential_score") or 0)), reverse=True)
    downside = list(groups.get("downside") or [])
    premium = list(groups.get("premium_collector") or [])
    upside = list(groups.get("upside") or [])

    ordinary_target = max(1, int(limit * 0.6))
    downside_target = max(1, int(limit * 0.2))
    premium_target = max(1, limit - ordinary_target - downside_target)
    selected: list[dict[str, Any]] = []
    seen_oracles: set[str] = set()

    def add_from(rows: list[dict[str, Any]], target: int) -> None:
        added = 0
        for row in rows:
            oracle_id = str(row.get("oracle_id") or "")
            if not oracle_id or oracle_id in seen_oracles:
                continue
            selected.append(row)
            seen_oracles.add(oracle_id)
            added += 1
            if added >= target or len(selected) >= limit:
                break

    add_from(ordinary, ordinary_target)
    if len(selected) < ordinary_target:
        add_from(upside, ordinary_target - len(selected))
    add_from(downside, downside_target)
    add_from(premium, premium_target)
    if len(selected) < limit:
        for rows in (ordinary, upside, downside, premium):
            add_from(rows, limit - len(selected))
            if len(selected) >= limit:
                break
    return selected[:limit]


@router.post("/youtube/collect-market", dependencies=[Depends(require_intelligence_token)])
async def collect_market_youtube_signals(
    limit: int = Query(default=10, ge=1, le=15),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Collect sourced YouTube attention for a small, market-wide daily shortlist."""
    if not os.getenv("YOUTUBE_API_KEY"):
        return {"status": "disabled", "reason": "YOUTUBE_API_KEY is not configured.", "candidates_checked": 0}
    from app.market import build_market_signals_payload

    payload = build_market_signals_payload(db, limit=15, days=90)
    candidates = select_youtube_market_candidates(payload, limit=limit)
    results = []
    errors = []
    for candidate in candidates:
        try:
            collected = await collect_youtube_attention(db, candidate["oracle_id"], days=30)
            results.append({
                "oracle_id": candidate["oracle_id"],
                "name": candidate.get("name"),
                "matched_videos": int(collected.get("matched_videos") or 0),
                "stored": int(collected.get("stored") or 0),
                "updated": int(collected.get("updated") or 0),
            })
        except HTTPException as exc:
            errors.append({"card": candidate.get("name"), "status_code": exc.status_code, "detail": exc.detail})
            if exc.status_code in {502, 503}:
                break
        except httpx.TimeoutException:
            errors.append({"card": candidate.get("name"), "status_code": 504, "detail": "YouTube request timed out."})
            break
        except httpx.RequestError:
            errors.append({"card": candidate.get("name"), "status_code": 502, "detail": "Could not reach YouTube."})
            break
    return {
        "status": "partial" if errors else "completed",
        "candidates_checked": len(results) + len(errors),
        "matched_videos": sum(int(item.get("matched_videos") or 0) for item in results),
        "stored": sum(int(item.get("stored") or 0) for item in results),
        "updated": sum(int(item.get("updated") or 0) for item in results),
        "limit": limit,
        "search_budget_note": "At most one YouTube search.list request per selected Oracle card; this daily job is capped at 10 cards and 10 results per card, prioritizing ordinary breakouts while reserving slots for downside and premium segments.",
        "results": results,
        "errors": errors,
    }


@router.post("/youtube/collect/{oracle_id}", dependencies=[Depends(require_intelligence_token)])
async def collect_youtube_card_signals(
    oracle_id: str,
    days: int = Query(default=30, ge=1, le=90),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return await collect_youtube_attention(db, oracle_id, days)
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="YouTube API request timed out.")
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail="Could not reach the YouTube API.")
