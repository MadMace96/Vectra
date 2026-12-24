"""Competitive decklist ingestion and format-specific adoption intelligence.

TopDeck data is only imported when the API key is configured. Player names and
IDs are never persisted; a one-way per-deck key is used for idempotent updates.
All records retain provider event time and retrieval time to support as-of
analysis and prevent future-data leakage.
"""
import asyncio
import hashlib
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import and_, func, select
from sqlalchemy.orm import aliased, Session

from app.database import get_db
from app.competitive_models import CompetitiveDeck, CompetitiveDeckCard, CompetitiveEvent, utc_now

router = APIRouter(prefix="/api/v1/competitive", tags=["competitive intelligence"])
TOPDECK_API = "https://topdeck.gg/api/v2/tournaments"
TOPDECK_CREDIT = {"name": "TopDeck.gg", "url": "https://topdeck.gg"}


def require_competitive_token(x_vectra_token: str | None = Header(default=None, alias="X-Vectra-Token")) -> None:
    expected = os.getenv("VECTRA_API_TOKEN")
    if not expected:
        raise HTTPException(status_code=503, detail="Competitive ingestion is not configured.")
    if not x_vectra_token or not __import__("secrets").compare_digest(x_vectra_token, expected):
        raise HTTPException(status_code=401, detail="Invalid API token.")


def _key(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _positive_count(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def parse_deck_cards(deck_obj: Any = None, decklist: Any = None) -> list[dict[str, Any]]:
    """Normalize TopDeck structured deck objects or common plaintext decklists."""
    found: dict[tuple[str, str], dict[str, Any]] = {}

    def add(name: Any, count: Any, board: str) -> None:
        if not isinstance(name, str):
            return
        clean = re.sub(r"\s+", " ", name).strip()
        qty = _positive_count(count)
        if not clean or not qty or len(clean) > 300:
            return
        normalized = clean.casefold()
        key = (board, normalized)
        found[key] = {"card_name": clean, "card_name_key": normalized, "quantity": qty, "board": board}

    if isinstance(deck_obj, dict):
        for section, cards in deck_obj.items():
            label = str(section).casefold()
            board = "sideboard" if "side" in label else "commander" if any(x in label for x in ("commander", "companion", "background")) else "mainboard"
            if not isinstance(cards, dict):
                continue
            for name, detail in cards.items():
                count = detail.get("count", 1) if isinstance(detail, dict) else detail
                add(name, count, board)

    if not found and isinstance(decklist, str):
        board = "mainboard"
        for raw_line in decklist.splitlines():
            line = raw_line.strip().lstrip("*").strip()
            if not line or line.startswith("//") or line.startswith("#"):
                continue
            header = line.casefold().strip(":[] ")
            if "sideboard" in header or header in {"side", "sb"}:
                board = "sideboard"
                continue
            if any(token in header for token in ("commander", "companion", "background")) and not re.match(r"^\d+\s+", line):
                board = "commander"
                continue
            match = re.match(r"^(\d+)\s*[xX]?\s+(.+?)\s*$", line)
            if match:
                add(match.group(2), match.group(1), board)
                continue
            suffix = re.match(r"^(.+?)\s+[xX](\d+)\s*$", line)
            if suffix:
                add(suffix.group(1), suffix.group(2), board)
    return list(found.values())


def _event_payload(payload: dict[str, Any], provider: str = "topdeck") -> tuple[dict[str, Any], list[dict[str, Any]]]:
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    event_id = data.get("TID") or data.get("tid")
    if not event_id:
        raise ValueError("Tournament payload is missing TID.")
    timestamp = data.get("startDate") or data.get("start_date")
    if not timestamp:
        raise ValueError("Tournament payload is missing startDate.")
    started_at = datetime.fromtimestamp(float(timestamp), tz=timezone.utc)
    if started_at > datetime.now(timezone.utc) + timedelta(minutes=5):
        raise ValueError("Tournament start time is in the future; refusing to import it into historical analysis.")
    standings = payload.get("standings") if isinstance(payload.get("standings"), list) else data.get("standings", [])
    if not isinstance(standings, list):
        standings = []
    event = {
        "provider_event_id": str(event_id)[:160],
        "name": str(data.get("tournamentName") or data.get("name") or "Unnamed event")[:300],
        "game": str(data.get("game") or "Magic: The Gathering")[:80],
        "format": str(data.get("format") or "Unknown")[:60],
        "started_at": started_at,
        "participant_count": _positive_count(data.get("participantCount") or data.get("participants") or data.get("registeredCount") or data.get("players")),
        "top_cut_size": _positive_count(data.get("topCut")),
        "source_url": (str(data.get("bracketUrl") or f"https://api.spicerack.gg/api/export-decklists/?event_id={event_id}") if provider == "spicerack" else f"https://topdeck.gg/event/{event_id}"),
    }
    return event, standings


def import_topdeck_event(db: Session, payload: dict[str, Any], provider: str = "topdeck") -> dict[str, int]:
    event_data, standings = _event_payload(payload, provider=provider)
    event = db.scalar(select(CompetitiveEvent).where(
        CompetitiveEvent.provider == provider,
        CompetitiveEvent.provider_event_id == event_data["provider_event_id"],
    ))
    now = utc_now()
    if event is None:
        event = CompetitiveEvent(provider=provider, retrieved_at=now, **event_data)
        db.add(event)
        db.flush()
    else:
        for key, value in event_data.items():
            setattr(event, key, value)
        event.retrieved_at = now

    imported_decks = 0
    imported_cards = 0
    occurrence_counts: dict[str, int] = {}
    for row in standings:
        if not isinstance(row, dict):
            continue
        structured = row.get("deckObj")
        decklist = row.get("decklist") or row.get("decklist_text")
        cards = parse_deck_cards(structured, decklist)
        if not cards:
            continue
        list_hash = _key(repr(sorted((c["board"], c["card_name_key"], c["quantity"]) for c in cards)))
        # Use only public deck contents and tournament result fields for stable identity.
        # Player names and IDs are deliberately ignored and never stored or hashed.
        standing = _positive_count(row.get("standing"))
        result_key = f"{event.provider_event_id}:{standing}:{row.get('wins')}:{row.get('draws')}:{row.get('losses')}:{list_hash}"
        occurrence_counts[result_key] = occurrence_counts.get(result_key, 0) + 1
        deck_key = _key(f"{result_key}:{occurrence_counts[result_key]}")
        deck = db.scalar(select(CompetitiveDeck).where(
            CompetitiveDeck.event_id == event.id,
            CompetitiveDeck.deck_key == deck_key,
        ))
        if deck is None:
            deck = CompetitiveDeck(event_id=event.id, deck_key=deck_key, decklist_hash=list_hash)
            db.add(deck)
            db.flush()
        deck.standing = _positive_count(row.get("standing")) or None
        deck.wins = _positive_count(row.get("wins")) if row.get("wins") is not None else None
        deck.draws = _positive_count(row.get("draws")) if row.get("draws") is not None else None
        deck.losses = _positive_count(row.get("losses")) if row.get("losses") is not None else None
        try:
            deck.win_rate = float(row["winRate"]) if row.get("winRate") is not None else None
        except (TypeError, ValueError):
            deck.win_rate = None
        deck.archetype = str(row.get("archetype") or "")[:160] or None
        deck.commander = str(row.get("leader") or "")[:300] or None
        deck.decklist_hash = list_hash
        deck.source_updated_at = now
        db.query(CompetitiveDeckCard).filter(CompetitiveDeckCard.deck_id == deck.id).delete()
        for card in cards:
            db.add(CompetitiveDeckCard(deck_id=deck.id, **card))
            imported_cards += 1
        imported_decks += 1

    db.commit()
    return {"events": 1, "decks": imported_decks, "card_rows": imported_cards}


@router.post("/import/topdeck", dependencies=[Depends(require_competitive_token)])
def import_topdeck(payload: dict[str, Any], db: Session = Depends(get_db)) -> dict[str, Any]:
    """Import one completed TopDeck event payload; useful for controlled backfills."""
    try:
        counts = import_topdeck_event(db, payload)
    except (ValueError, TypeError, OverflowError) as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"status": "completed", "source": TOPDECK_CREDIT, **counts}


@router.post("/sync/topdeck", dependencies=[Depends(require_competitive_token)])
async def sync_topdeck(
    format: str = Query(default="Modern", min_length=2, max_length=60),
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Fetch completed event/decklist data for one format using the server-side API key."""
    api_key = os.getenv("TOPDECK_API_KEY")
    if not api_key:
        raise HTTPException(status_code=503, detail="Add TOPDECK_API_KEY to the API service environment to enable automatic tournament sync.")
    body = {
        "game": "Magic: The Gathering",
        "format": format,
        "last": days,
        "columns": ["name", "id", "decklist", "wins", "draws", "losses", "winRate"],
    }
    async with httpx.AsyncClient(timeout=45) as client:
        try:
            response = await client.post(TOPDECK_API, json=body, headers={"Authorization": api_key, "Content-Type": "application/json"})
            response.raise_for_status()
            payload = response.json()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 429:
                raise HTTPException(status_code=429, detail="TopDeck rate limit reached; retry after its rate-limit window.") from exc
            raise HTTPException(status_code=502, detail=f"TopDeck returned HTTP {exc.response.status_code}.") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(status_code=502, detail="Unable to retrieve tournament data from TopDeck.") from exc

    events = payload if isinstance(payload, list) else payload.get("data", [])
    imported = {"events": 0, "decks": 0, "card_rows": 0}
    skipped = 0
    for item in events:
        if not isinstance(item, dict):
            skipped += 1
            continue
        try:
            result = import_topdeck_event(db, item)
            for key in imported:
                imported[key] += result[key]
        except (ValueError, TypeError, OverflowError):
            db.rollback()
            skipped += 1
    return {
        "status": "completed",
        "format": format,
        "lookback_days": days,
        **imported,
        "skipped_events": skipped,
        "source": TOPDECK_CREDIT,
        "note": "TopDeck event/decklist coverage depends on public decklist availability; events without public decklists are not counted as deck adoption.",
    }



SPICERACK_API = "https://api.spicerack.gg/api/export-decklists/"
SPICERACK_FORMATS = {"STANDARD": "Standard", "PIONEER": "Pioneer", "MODERN": "Modern", "LEGACY": "Legacy", "PAUPER": "Pauper"}


@router.post("/sync/spicerack", dependencies=[Depends(require_competitive_token)])
async def sync_spicerack(days: int = Query(default=14, ge=1, le=90), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Collect documented public Spicerack tournament decklists across constructed formats."""
    imported = {"events": 0, "decks": 0, "card_rows": 0}
    format_results: dict[str, dict[str, int]] = {}
    skipped_by_format: dict[str, int] = {}
    async with httpx.AsyncClient(timeout=45, headers={"Accept": "application/json", "User-Agent": "Vectra-MTG-Market-Research/1.0"}) as client:
        for index, (code, label) in enumerate(SPICERACK_FORMATS.items()):
            if index:
                await asyncio.sleep(1.1)  # keep public-source polling conservative
            try:
                response = await client.get(SPICERACK_API, params={"num_days": days, "event_format": code, "decklist_as_text": "true"})
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, list):
                    raise ValueError("Spicerack response was not a JSON array")
            except httpx.HTTPStatusError as exc:
                raise HTTPException(status_code=502, detail=f"Spicerack returned HTTP {exc.response.status_code} for {label}.") from exc
            except (httpx.HTTPError, ValueError) as exc:
                raise HTTPException(status_code=502, detail=f"Unable to retrieve Spicerack {label} decklists.") from exc
            counts = {"events": 0, "decks": 0, "card_rows": 0}
            skipped = 0
            for event in payload:
                if not isinstance(event, dict):
                    skipped += 1
                    continue
                normalized = {
                    "TID": event.get("TID"), "tournamentName": event.get("tournamentName"),
                    "format": label, "game": "Magic: The Gathering", "players": event.get("players"),
                    "startDate": event.get("startDate"), "topCut": event.get("topCut"),
                    "standings": [
                        {"standing": index + 1, "wins": _positive_count(row.get("winsSwiss")) + _positive_count(row.get("winsBracket")),
                         "losses": _positive_count(row.get("lossesSwiss")) + _positive_count(row.get("lossesBracket")),
                         "draws": _positive_count(row.get("draws")), "decklist_text": row.get("decklist_text")}
                        for index, row in enumerate(event.get("standings", [])) if isinstance(row, dict)
                    ],
                }
                try:
                    result = import_topdeck_event(db, normalized, provider="spicerack")
                    for key in counts:
                        counts[key] += result[key]
                except (ValueError, TypeError, OverflowError):
                    db.rollback()
                    skipped += 1
            format_results[label] = counts
            skipped_by_format[label] = skipped
            for key in imported:
                imported[key] += counts[key]
    return {
        "status": "completed", "provider": {"name": "Spicerack", "url": "https://docs.spicerack.gg/api-reference/public-decklist-database"},
        "lookback_days": days, "formats": format_results, "skipped_events_by_format": skipped_by_format,
        **imported,
        "coverage_note": "Public decklists from participating stores/events, not all tournament entrants or total format play. Missing decklists are not zero adoption.",
    }

@router.get("/cards")
def competitive_card_adoption(
    format: str = Query(min_length=2, max_length=60),
    days: int = Query(default=30, ge=1, le=365),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return format-specific deck adoption, copies, event coverage and top-cut context."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    rows = db.execute(
        select(
            CompetitiveDeckCard.card_name,
            CompetitiveDeckCard.card_name_key,
            func.count(func.distinct(CompetitiveDeck.id)).label("deck_count"),
            func.sum(CompetitiveDeckCard.quantity).label("copies"),
            func.count(func.distinct(CompetitiveEvent.id)).label("event_count"),
            func.count(func.distinct(CompetitiveDeck.id)).filter(
                CompetitiveEvent.top_cut_size > 0,
                CompetitiveDeck.standing.is_not(None),
                CompetitiveDeck.standing <= CompetitiveEvent.top_cut_size,
            ).label("top_cut_decks"),
        )
        .join(CompetitiveDeck, CompetitiveDeckCard.deck_id == CompetitiveDeck.id)
        .join(CompetitiveEvent, CompetitiveDeck.event_id == CompetitiveEvent.id)
        .where(
            CompetitiveDeckCard.board == "mainboard",
            CompetitiveEvent.format == format,
            CompetitiveEvent.started_at >= cutoff,
        )
        .group_by(CompetitiveDeckCard.card_name, CompetitiveDeckCard.card_name_key)
        .order_by(func.count(func.distinct(CompetitiveDeck.id)).desc(), func.sum(CompetitiveDeckCard.quantity).desc())
        .limit(limit)
    ).all()
    total_decks = int(db.scalar(
        select(func.count(func.distinct(CompetitiveDeck.id)))
        .join(CompetitiveDeckCard, CompetitiveDeckCard.deck_id == CompetitiveDeck.id)
        .join(CompetitiveEvent, CompetitiveDeck.event_id == CompetitiveEvent.id)
        .where(
            CompetitiveDeckCard.board == "mainboard",
            CompetitiveEvent.format == format,
            CompetitiveEvent.started_at >= cutoff,
        )
    ) or 0)
    events = int(db.scalar(
        select(func.count(CompetitiveEvent.id)).where(CompetitiveEvent.format == format, CompetitiveEvent.started_at >= cutoff)
    ) or 0)
    return {
        "format": format,
        "lookback_days": days,
        "events_with_decklists": events,
        "decks_with_decklists": total_decks,
        "cards": [{
            "name": row.card_name,
            "decks": int(row.deck_count or 0),
            "copies": int(row.copies or 0),
            "event_count": int(row.event_count or 0),
            "adoption_pct": round(int(row.deck_count or 0) / total_decks * 100, 2) if total_decks else None,
            "top_cut_decks": int(row.top_cut_decks or 0),
            "top_cut_share_pct": round(int(row.top_cut_decks or 0) / int(row.deck_count or 1) * 100, 2) if row.deck_count else None,
        } for row in rows],
        "methodology": "Adoption is the share of imported mainboard decklists containing a card in the selected format and window; sideboards are excluded. It is not the share of all tournament entrants unless all entrants submitted public decklists. Top-cut share is descriptive and not a causal win-rate estimate.",
        "sources": [TOPDECK_CREDIT, {"name": "Spicerack", "url": "https://docs.spicerack.gg/api-reference/public-decklist-database"}],
    }


@router.get("/partners")
def competitive_card_partners(
    card_name: str = Query(min_length=1, max_length=300),
    format: str = Query(min_length=2, max_length=60),
    days: int = Query(default=90, ge=1, le=365),
    limit: int = Query(default=50, ge=1, le=200),
    min_pair_decks: int = Query(default=2, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Rank mainboard co-occurrence with support, confidence and lift.

    This is observed decklist association, not proof of causal synergy. The
    denominator is only imported public decklists in the requested format.
    """
    normalized = card_name.casefold().strip()
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    card_a = aliased(CompetitiveDeckCard)
    card_b = aliased(CompetitiveDeckCard)

    total_decks = int(db.scalar(
        select(func.count(func.distinct(CompetitiveDeck.id)))
        .join(CompetitiveDeckCard, CompetitiveDeckCard.deck_id == CompetitiveDeck.id)
        .join(CompetitiveEvent, CompetitiveDeck.event_id == CompetitiveEvent.id)
        .where(
            CompetitiveDeckCard.board == "mainboard",
            CompetitiveEvent.format == format,
            CompetitiveEvent.started_at >= cutoff,
        )
    ) or 0)
    all_counts = db.execute(
        select(
            CompetitiveDeckCard.card_name_key,
            func.min(CompetitiveDeckCard.card_name).label("card_name"),
            func.count(func.distinct(CompetitiveDeck.id)).label("deck_count"),
        )
        .join(CompetitiveDeck, CompetitiveDeckCard.deck_id == CompetitiveDeck.id)
        .join(CompetitiveEvent, CompetitiveDeck.event_id == CompetitiveEvent.id)
        .where(
            CompetitiveDeckCard.board == "mainboard",
            CompetitiveEvent.format == format,
            CompetitiveEvent.started_at >= cutoff,
        )
        .group_by(CompetitiveDeckCard.card_name_key)
    ).all()
    counts = {row.card_name_key: {"name": row.card_name, "decks": int(row.deck_count or 0)} for row in all_counts}
    card_decks = counts.get(normalized, {}).get("decks", 0)
    if not card_decks or not total_decks:
        return {
            "card": card_name,
            "format": format,
            "lookback_days": days,
            "decks_with_card": 0,
            "decks_with_decklists": total_decks,
            "partners": [],
            "methodology": "Mainboard-only co-occurrence among imported public decklists. Association is not causation and may reflect archetype structure.",
            "source": TOPDECK_CREDIT,
        }

    pair_rows = db.execute(
        select(
            card_b.card_name,
            card_b.card_name_key,
            func.count(func.distinct(card_a.deck_id)).label("pair_decks"),
            func.sum(card_b.quantity).label("partner_copies"),
            func.count(func.distinct(CompetitiveEvent.id)).label("event_count"),
            func.count(func.distinct(CompetitiveDeck.id)).filter(
                CompetitiveEvent.top_cut_size > 0,
                CompetitiveDeck.standing.is_not(None),
                CompetitiveDeck.standing <= CompetitiveEvent.top_cut_size,
            ).label("top_cut_pair_decks"),
        )
        .select_from(card_a)
        .join(card_b, and_(
            card_a.deck_id == card_b.deck_id,
            card_a.board == "mainboard",
            card_b.board == "mainboard",
            card_b.card_name_key != normalized,
        ))
        .join(CompetitiveDeck, CompetitiveDeck.id == card_a.deck_id)
        .join(CompetitiveEvent, CompetitiveEvent.id == CompetitiveDeck.event_id)
        .where(
            card_a.card_name_key == normalized,
            card_a.board == "mainboard",
            CompetitiveEvent.format == format,
            CompetitiveEvent.started_at >= cutoff,
        )
        .group_by(card_b.card_name, card_b.card_name_key)
        .having(func.count(func.distinct(card_a.deck_id)) >= min_pair_decks)
        .order_by(func.count(func.distinct(card_a.deck_id)).desc(), func.sum(card_b.quantity).desc())
        .limit(limit)
    ).all()

    partners = []
    for row in pair_rows:
        pair_decks = int(row.pair_decks or 0)
        partner_decks = counts.get(row.card_name_key, {}).get("decks", 0)
        partners.append({
            "name": row.card_name,
            "shared_decks": pair_decks,
            "partner_decks": partner_decks,
            "average_copies_in_shared_decks": round(float(row.partner_copies or 0) / pair_decks, 2) if pair_decks else None,
            "event_count": int(row.event_count or 0),
            "top_cut_shared_decks": int(row.top_cut_pair_decks or 0),
            "top_cut_share_pct": round(int(row.top_cut_pair_decks or 0) / pair_decks * 100, 2) if pair_decks else None,
            "support_pct": round(pair_decks / total_decks * 100, 2),
            "confidence_pct": round(pair_decks / card_decks * 100, 2),
            "lift": round((pair_decks * total_decks) / (card_decks * partner_decks), 3) if partner_decks else None,
        })
    return {
        "card": counts[normalized]["name"],
        "format": format,
        "lookback_days": days,
        "decks_with_card": card_decks,
        "decks_with_decklists": total_decks,
        "partners": partners,
        "methodology": "Mainboard-only co-occurrence among imported public decklists. Support is the share of all imported decklists containing both cards; confidence is the share of decks with the selected card that also contain the partner; lift compares observed co-occurrence with independence. Lift is descriptive, not proof of synergy or causation. Decklists may not cover every tournament entrant.",
        "source": TOPDECK_CREDIT,
    }
