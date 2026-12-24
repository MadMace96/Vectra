"""Scryfall-backed MTG gameplay and printing intelligence.

Mechanical roles are transparent text-pattern hints, not rules-engine judgments
or proof that a card is good in a format. The model stores its classifier version
so future improvements can be measured and backtested independently.
"""
import hashlib
import json
from decimal import Decimal, InvalidOperation
import os
import secrets
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field, HttpUrl

from app.database import get_db
from app.card_intelligence_models import CardCollectibleProfile, CardCulturalSignal, CardOracleProfile, CardOracleSnapshot, CardPrintingProfile, CardSynergyObservation, utc_now
from app.models import TrackedPrinting

router = APIRouter(prefix="/api/v1/intelligence", tags=["card intelligence"])
ROLE_VERSION = "oracle-text-rules-v1"


def infer_mechanical_roles(type_line: str | None, oracle_text: str | None, keywords: list[str] | None = None) -> list[str]:
    """Return explainable card-function hints from printed Oracle text and types."""
    text = (oracle_text or "").casefold()
    types = (type_line or "").casefold()
    keyword_set = {str(item).casefold() for item in (keywords or [])}
    roles: set[str] = set()

    patterns = {
        "mana_ramp": r"\badd\s+(?:\{[wubrgc]\}|one\b|two\b|three\b|four\b|five\b|x\b)",
        "card_draw": r"\bdraw\s+(?:a|one|two|three|four|five|x|that many)\s+cards?\b",
        "tutor": r"\bsearch your library for\b",
        "targeted_removal": r"\b(?:destroy|exile) target\b|\bdeals?\s+\d+\s+damage to target\b",
        "board_wipe": r"\b(?:destroy|exile) all\b|\beach creature gets -\d+/-\d+\b",
        "counterspell": r"\bcounter target spell\b",
        "graveyard_recursion": r"\breturn target\b.{0,100}\bfrom your graveyard\b",
        "token_generation": r"\bcreate\b.{0,100}\btoken\b",
        "protection": r"\b(?:hexproof|indestructible|protection from|phase out)\b",
        "discard": r"\b(?:target player|each opponent|each player) discards?\b",
        "extra_turn": r"\btake an extra turn\b",
        "life_gain": r"\bgain\s+(?:\d+|x|that much)\s+life\b",
        "sacrifice_synergy": r"\bsacrifice a (?:creature|permanent|artifact|token)\b",
        "graveyard_synergy": r"\bgraveyard\b",
        "land_synergy": r"\blandfall\b|\blands? you control\b",
        "artifact_synergy": r"\bartifact\b",
        "enchantment_synergy": r"\benchantment\b",
        "creature_synergy": r"\bcreature\b",
    }
    for role, pattern in patterns.items():
        if re.search(pattern, text):
            roles.add(role)
    if "landfall" in keyword_set:
        roles.add("land_synergy")
    if "creature" in types:
        roles.add("creature_card")
    if "artifact" in types:
        roles.add("artifact_card")
    if "enchantment" in types:
        roles.add("enchantment_card")
    if "planeswalker" in types:
        roles.add("planeswalker_card")
    if "instant" in types or "sorcery" in types:
        roles.add("spell_card")
    return sorted(roles)


def _card_text(card: dict[str, Any], field: str) -> str | None:
    direct = card.get(field)
    if isinstance(direct, str) and direct:
        return direct
    faces = card.get("card_faces")
    if isinstance(faces, list):
        values = [str(face.get(field) or "") for face in faces if isinstance(face, dict) and face.get(field)]
        if values:
            return " // ".join(values)
    return None


def _safe_mana_value(value: Any) -> float | None:
    if value is None:
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not parsed.is_finite() or abs(parsed) > Decimal("999999999.999"):
        return None
    return float(parsed)




COLLECTOR_TREATMENT_PROMO_TYPES = {
    "serialized", "surgefoil", "textured", "galaxyfoil", "halofoil",
    "fracturefoil", "confettifoil", "neonink", "ripplefoil", "raisedfoil",
}


def classify_printing_collector_segment(card: dict[str, Any]) -> tuple[str, list[str]]:
    """Conservative exact-printing classification; ordinary foil/showcase is not enough."""
    promo_types = {
        str(value).casefold().replace("-", "").replace("_", "")
        for value in (card.get("promo_types") or [])
    }
    normalized_special = {value.replace("-", "").replace("_", "") for value in COLLECTOR_TREATMENT_PROMO_TYPES}
    reasons: list[str] = []
    if bool(card.get("reserved", False)):
        reasons.append("reserved_list_printing")
    if "serialized" in promo_types:
        reasons.append("serialized_printing")
    special = sorted(promo_types & normalized_special - {"serialized"})
    reasons.extend(f"scarce_special_treatment:{value}" for value in special)
    return ("premium_collector", reasons) if reasons else ("ordinary", [])


def upsert_scryfall_metadata(db: Session, card: dict[str, Any]) -> bool:
    """Upsert one Scryfall card object; returns False when no usable printing ID exists."""
    scryfall_id = str(card.get("id") or "")
    if not scryfall_id:
        return False
    now = utc_now()
    oracle_id = str(card.get("oracle_id") or "") or None
    oracle_text = _card_text(card, "oracle_text")
    type_line = _card_text(card, "type_line")
    mana_cost = _card_text(card, "mana_cost")
    keywords = card.get("keywords") if isinstance(card.get("keywords"), list) else []
    if oracle_id:
        # Several printings can share one Oracle ID in the same Scryfall sync.
        # Cache pending ORM objects too: autoflush is disabled in the API sessions.
        profile_cache = db.info.setdefault("_card_oracle_profiles", {})
        profile = profile_cache.get(oracle_id)
        if profile is None:
            profile = db.get(CardOracleProfile, oracle_id)
            if profile is not None:
                profile_cache[oracle_id] = profile
        values = {
            "name": str(card.get("name") or "Unknown card")[:300],
            "mana_cost": mana_cost[:120] if mana_cost else None,
            "mana_value": _safe_mana_value(card.get("cmc")),
            "type_line": type_line[:300] if type_line else None,
            "oracle_text": oracle_text,
            "colors": card.get("colors") if isinstance(card.get("colors"), list) else [],
            "color_identity": card.get("color_identity") if isinstance(card.get("color_identity"), list) else [],
            "keywords": keywords,
            "legalities": card.get("legalities") if isinstance(card.get("legalities"), dict) else {},
            "produced_mana": card.get("produced_mana") if isinstance(card.get("produced_mana"), list) else [],
            "mechanical_roles": infer_mechanical_roles(type_line, oracle_text, keywords),
            "role_version": ROLE_VERSION,
            "reserved_list": bool(card.get("reserved", False)),
            "edhrec_rank": int(card["edhrec_rank"]) if isinstance(card.get("edhrec_rank"), int) and card["edhrec_rank"] > 0 else None,
            "updated_at": now,
        }
        snapshot = {key: value for key, value in values.items() if key != "updated_at"}
        profile_hash = hashlib.sha256(
            json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode("utf-8")
        ).hexdigest()
        snapshot_cache = db.info.setdefault("_card_oracle_snapshot_hashes", {})
        latest_hash = snapshot_cache.get(oracle_id)
        if latest_hash is None:
            latest_hash = db.scalar(
                select(CardOracleSnapshot.profile_hash)
                .where(CardOracleSnapshot.oracle_id == oracle_id)
                .order_by(CardOracleSnapshot.captured_at.desc())
                .limit(1)
            )
        if latest_hash != profile_hash:
            db.add(CardOracleSnapshot(
                oracle_id=oracle_id,
                profile_hash=profile_hash,
                captured_at=now,
                snapshot=snapshot,
            ))
        snapshot_cache[oracle_id] = profile_hash

        if profile is None:
            profile = CardOracleProfile(oracle_id=oracle_id, **values)
            db.add(profile)
            profile_cache[oracle_id] = profile
        else:
            for key, value in values.items():
                setattr(profile, key, value)

    printing = db.get(CardPrintingProfile, scryfall_id)
    released = card.get("released_at")
    try:
        released_at = date.fromisoformat(str(released)) if released else None
    except ValueError:
        released_at = None
    collector_segment, collector_reasons = classify_printing_collector_segment(card)
    promo_types_for_printing = card.get("promo_types") if isinstance(card.get("promo_types"), list) else []
    printing_values = {
        "oracle_id": oracle_id,
        "set_code": str(card.get("set") or "unknown")[:20],
        "set_name": str(card.get("set_name") or "")[:120] or None,
        "collector_number": str(card.get("collector_number") or "")[:40] or None,
        "rarity": str(card.get("rarity") or "")[:24] or None,
        "released_at": released_at,
        "finishes": card.get("finishes") if isinstance(card.get("finishes"), list) else [],
        "reprint": bool(card.get("reprint", False)),
        "promo": bool(card.get("promo", False)),
        "digital": bool(card.get("digital", False)),
        "language": str(card.get("lang") or "")[:12] or None,
        "frame_effects": card.get("frame_effects") if isinstance(card.get("frame_effects"), list) else [],
        "reserved_list": bool(card.get("reserved", False)),
        "is_serialized": any(str(value).casefold() == "serialized" for value in promo_types_for_printing),
        "collector_segment": collector_segment,
        "collector_reasons": collector_reasons,
        "updated_at": now,
    }
    if printing is None:
        db.add(CardPrintingProfile(scryfall_id=scryfall_id, **printing_values))
    else:
        for key, value in printing_values.items():
            setattr(printing, key, value)

    collectible_values = {
        "artist": str(card.get("artist") or "")[:180] or None,
        "illustration_id": str(card.get("illustration_id") or "")[:36] or None,
        "flavor_name": str(card.get("flavor_name") or "")[:300] or None,
        "border_color": str(card.get("border_color") or "")[:30] or None,
        "frame": str(card.get("frame") or "")[:30] or None,
        "promo_types": card.get("promo_types") if isinstance(card.get("promo_types"), list) else [],
        "full_art": bool(card.get("full_art", False)),
        "textless": bool(card.get("textless", False)),
        "story_spotlight": bool(card.get("story_spotlight", False)),
        "variation": bool(card.get("variation", False)),
        "security_stamp": str(card.get("security_stamp") or "")[:30] or None,
        "watermark": str(card.get("watermark") or "")[:80] or None,
        "flavor_text": _card_text(card, "flavor_text"),
        "updated_at": now,
    }
    collectible = db.get(CardCollectibleProfile, scryfall_id)
    collectible_cache = db.info.setdefault("_card_collectible_profiles", {})
    if collectible is None:
        collectible = collectible_cache.get(scryfall_id)
    if collectible is None:
        collectible = CardCollectibleProfile(scryfall_id=scryfall_id, **collectible_values)
        db.add(collectible)
        collectible_cache[scryfall_id] = collectible
    else:
        for key, value in collectible_values.items():
            setattr(collectible, key, value)
        collectible_cache[scryfall_id] = collectible
    return True




# Curated, explainable theme vocabulary. These are discovery hints, not a
# Magic rules engine; ambiguous/generic words are intentionally omitted.
_THEME_TERMS = (
    "merfolk", "sea monster", "kraken", "leviathan", "serpent", "octopus",
    "whale", "fish", "pirate", "dragon", "dinosaur", "elf", "goblin",
    "zombie", "vampire", "angel", "demon", "wizard", "warrior", "knight",
    "sliver", "elemental", "horror", "spirit", "faerie", "cat", "dog",
    "artifact", "equipment", "aura", "treasure", "food", "clue", "landfall",
    "graveyard", "sacrifice", "token", "counter", "historic", "energy",
    "saga", "vehicle", "mount", "instant", "sorcery", "enchantment",
)

_ROLE_COMPLEMENTS = {
    "token_generation": {"creature_card", "sacrifice_synergy", "card_draw"},
    "mana_ramp": {"card_draw", "tutor", "land_synergy"},
    "graveyard_synergy": {"graveyard_recursion", "sacrifice_synergy"},
    "land_synergy": {"mana_ramp", "card_draw", "tutor"},
    "artifact_synergy": {"artifact_card", "sacrifice_synergy"},
    "enchantment_synergy": {"enchantment_card", "tutor"},
    "creature_synergy": {"creature_card", "protection", "card_draw"},
    "sacrifice_synergy": {"token_generation", "graveyard_recursion"},
    "card_draw": {"mana_ramp", "protection", "targeted_removal"},
}


def infer_synergy_tags(type_line: str | None, oracle_text: str | None) -> list[str]:
    """Extract broad, human-readable themes for candidate discovery."""
    combined = ((type_line or "") + " " + (oracle_text or "")).casefold()
    tags = []
    for term in _THEME_TERMS:
        if re.search(r"(?<![a-z])" + re.escape(term) + r"(?![a-z])", combined):
            tags.append(term.replace(" ", "_"))
    return sorted(set(tags))


def rank_synergy_candidates(source: CardOracleProfile, candidates: list[CardOracleProfile], limit: int = 20) -> list[dict[str, Any]]:
    """Rank candidates using shared themes and complementary gameplay roles."""
    source_tags = set(infer_synergy_tags(source.type_line, source.oracle_text))
    source_roles = set(source.mechanical_roles or [])
    source_identity = {str(color) for color in (source.color_identity or [])}
    ranked: list[dict[str, Any]] = []
    for candidate in candidates:
        if candidate.oracle_id == source.oracle_id:
            continue
        candidate_identity = {str(color) for color in (candidate.color_identity or [])}
        if not candidate_identity.issubset(source_identity):
            continue
        candidate_tags = set(infer_synergy_tags(candidate.type_line, candidate.oracle_text))
        shared = sorted(source_tags & candidate_tags)
        candidate_roles = set(candidate.mechanical_roles or [])
        complements = sorted({
            role
            for source_role in source_roles
            for role in _ROLE_COMPLEMENTS.get(source_role, set())
            if role in candidate_roles
        })
        score = len(shared) * 2.0 + len(complements) * 1.25
        if not score:
            continue
        reasons = ["Shared theme: " + tag.replace("_", " ") for tag in shared[:5]]
        reasons.extend("Complementary role: " + role.replace("_", " ") for role in complements[:4])
        ranked.append({
            "oracle_id": candidate.oracle_id,
            "name": candidate.name,
            "score": round(score, 2),
            "shared_themes": shared,
            "complementary_roles": complements,
            "reasons": reasons,
        })
    ranked.sort(key=lambda row: (-row["score"], row["name"].casefold(), row["oracle_id"]))
    return ranked[:limit]


class CulturalSignalInput(BaseModel):
    scryfall_id: str | None = Field(default=None, min_length=1, max_length=36)
    oracle_id: str | None = Field(default=None, min_length=1, max_length=36)
    source: str = Field(min_length=2, max_length=80)
    source_item_id: str = Field(min_length=1, max_length=180)
    source_url: HttpUrl
    category: str = Field(min_length=2, max_length=50)
    theme_tags: list[str] = Field(default_factory=list, max_length=30)
    headline: str = Field(min_length=3, max_length=500)
    published_at: datetime | None = None
    engagement_count: int | None = Field(default=None, ge=0)
    mention_count: int | None = Field(default=None, ge=0)
    sentiment: float | None = Field(default=None, ge=-1, le=1)
    evidence_confidence: float = Field(default=0.5, ge=0, le=1)
    metadata_json: dict[str, Any] = Field(default_factory=dict)


def require_intelligence_token(x_vectra_token: str | None = Header(default=None, alias="X-Vectra-Token")) -> None:
    expected = os.getenv("VECTRA_API_TOKEN")
    if not expected:
        raise HTTPException(status_code=503, detail="Cultural signal ingestion is not configured.")
    if not x_vectra_token or not secrets.compare_digest(x_vectra_token, expected):
        raise HTTPException(status_code=401, detail="Invalid API token.")


@router.post("/cultural-signals", dependencies=[Depends(require_intelligence_token)])
def ingest_cultural_signal(payload: CulturalSignalInput, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Store sourced fandom/collector evidence; no unsourced popularity is inferred."""
    if not payload.scryfall_id and not payload.oracle_id:
        raise HTTPException(status_code=422, detail="Provide a printing ID or Oracle ID.")
    if payload.scryfall_id and db.get(CardPrintingProfile, payload.scryfall_id) is None:
        raise HTTPException(status_code=404, detail="Printing profile not found; sync its Scryfall metadata first.")
    if payload.oracle_id and db.get(CardOracleProfile, payload.oracle_id) is None:
        raise HTTPException(status_code=404, detail="Oracle profile not found; sync its Scryfall metadata first.")
    source_url = str(payload.source_url)
    if not source_url.startswith("https://"):
        raise HTTPException(status_code=422, detail="Cultural evidence URLs must use HTTPS.")
    if payload.scryfall_id and payload.oracle_id:
        printing = db.get(CardPrintingProfile, payload.scryfall_id)
        if printing.oracle_id and printing.oracle_id != payload.oracle_id:
            raise HTTPException(status_code=422, detail="Printing and Oracle IDs do not refer to the same card.")
    target_key = f"printing:{payload.scryfall_id}" if payload.scryfall_id else f"oracle:{payload.oracle_id}"
    row = db.scalar(select(CardCulturalSignal).where(
        CardCulturalSignal.source == payload.source,
        CardCulturalSignal.source_item_id == payload.source_item_id,
        CardCulturalSignal.target_key == target_key,
    ))
    values = payload.model_dump(exclude={"source_url"})
    if payload.scryfall_id and not values.get("oracle_id"):
        values["oracle_id"] = db.get(CardPrintingProfile, payload.scryfall_id).oracle_id
    values["target_key"] = target_key
    values["source_url"] = source_url
    values["theme_tags"] = [tag[:80] for tag in payload.theme_tags]
    if row is None:
        row = CardCulturalSignal(**values)
        db.add(row)
    else:
        for key, value in values.items():
            setattr(row, key, value)
        row.observed_at = utc_now()
    db.commit()
    return {"status": "stored", "signal_id": row.id, "source": row.source, "category": row.category}


@router.get("/cards/{oracle_id}/cultural-signals")
def get_cultural_signals(oracle_id: str, days: int = Query(default=90, ge=1, le=730), db: Session = Depends(get_db)) -> dict[str, Any]:
    cutoff = utc_now() - timedelta(days=days)
    rows = db.scalars(
        select(CardCulturalSignal)
        .where(
            CardCulturalSignal.oracle_id == oracle_id,
            CardCulturalSignal.observed_at >= cutoff,
        )
        .order_by(CardCulturalSignal.observed_at.desc())
        .limit(100)
    ).all()
    return {
        "oracle_id": oracle_id,
        "lookback_days": days,
        "evidence_count": len(rows),
        "signals": [{
            "source": row.source,
            "source_item_id": row.source_item_id,
            "source_url": row.source_url,
            "category": row.category,
            "theme_tags": row.theme_tags,
            "headline": row.headline,
            "published_at": row.published_at.isoformat() if row.published_at else None,
            "observed_at": row.observed_at.isoformat(),
            "engagement_count": row.engagement_count,
            "mention_count": row.mention_count,
            "sentiment": float(row.sentiment) if row.sentiment is not None else None,
            "evidence_confidence": float(row.evidence_confidence),
        } for row in rows],
        "note": "Signals are source-attributed observations, not deduplicated unique collectors or proof of purchase demand.",
    }


@router.get("/cards/{oracle_id}")
def get_card_intelligence(oracle_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    profile = db.get(CardOracleProfile, oracle_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Card gameplay profile not found.")
    printings = db.scalars(
        select(CardPrintingProfile)
        .where(CardPrintingProfile.oracle_id == oracle_id)
        .order_by(CardPrintingProfile.released_at.desc().nullslast())
    ).all()
    snapshots = db.scalars(
        select(CardOracleSnapshot)
        .where(CardOracleSnapshot.oracle_id == oracle_id)
        .order_by(CardOracleSnapshot.captured_at.desc())
        .limit(25)
    ).all()
    collectible_rows = db.scalars(
        select(CardCollectibleProfile)
        .join(CardPrintingProfile, CardCollectibleProfile.scryfall_id == CardPrintingProfile.scryfall_id)
        .where(CardPrintingProfile.oracle_id == oracle_id)
    ).all()
    return {
        "oracle_id": profile.oracle_id,
        "name": profile.name,
        "mana_cost": profile.mana_cost,
        "mana_value": float(profile.mana_value) if profile.mana_value is not None else None,
        "type_line": profile.type_line,
        "oracle_text": profile.oracle_text,
        "colors": profile.colors,
        "color_identity": profile.color_identity,
        "keywords": profile.keywords,
        "legalities": profile.legalities,
        "produced_mana": profile.produced_mana,
        "mechanical_roles": profile.mechanical_roles,
        "role_classifier": profile.role_version,
        "reserved_list": profile.reserved_list,
        "updated_at": profile.updated_at.isoformat(),
        "history": [{
            "captured_at": row.captured_at.isoformat(),
            "profile_hash": row.profile_hash,
            "snapshot": row.snapshot,
        } for row in reversed(snapshots)],
        "collector_attributes": [{
            "scryfall_id": row.scryfall_id,
            "artist": row.artist,
            "illustration_id": row.illustration_id,
            "flavor_name": row.flavor_name,
            "border_color": row.border_color,
            "frame": row.frame,
            "promo_types": row.promo_types,
            "full_art": row.full_art,
            "textless": row.textless,
            "story_spotlight": row.story_spotlight,
            "variation": row.variation,
            "security_stamp": row.security_stamp,
            "watermark": row.watermark,
            "flavor_text": row.flavor_text,
        } for row in collectible_rows],
        "printings": [{
            "scryfall_id": row.scryfall_id,
            "set_code": row.set_code,
            "set_name": row.set_name,
            "collector_number": row.collector_number,
            "rarity": row.rarity,
            "released_at": row.released_at.isoformat() if row.released_at else None,
            "finishes": row.finishes,
            "reprint": row.reprint,
            "promo": row.promo,
            "digital": row.digital,
        } for row in printings],
        "methodology": "Mechanical roles are transparent Oracle-text pattern hints. Format legality is taken from Scryfall's current legality snapshot; neither field is a prediction of demand or competitive play.",
        "source": {"name": "Scryfall", "url": "https://scryfall.com"},
    }



@router.get("/cards/{oracle_id}/synergies")
def get_card_synergy_candidates(
    oracle_id: str,
    limit: int = Query(default=20, ge=1, le=50),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Discover theme and role connections among cards already in the tracked intelligence universe."""
    source = db.get(CardOracleProfile, oracle_id)
    if source is None:
        raise HTTPException(status_code=404, detail="Card gameplay profile not found; sync tracked printing intelligence first.")
    candidates = list(db.scalars(
        select(CardOracleProfile)
        .where(CardOracleProfile.oracle_id != oracle_id)
        .order_by(CardOracleProfile.name.asc())
        .limit(5000)
    ).all())
    ranked = rank_synergy_candidates(source, candidates, limit=limit)
    candidate_ids = [row["oracle_id"] for row in ranked]
    printing_rows = list(db.scalars(
        select(CardPrintingProfile)
        .join(TrackedPrinting, TrackedPrinting.scryfall_id == CardPrintingProfile.scryfall_id)
        .where(
            CardPrintingProfile.oracle_id.in_(candidate_ids) if candidate_ids else False,
            TrackedPrinting.active.is_(True),
        )
        .order_by(CardPrintingProfile.released_at.desc().nullslast())
    ).all()) if candidate_ids else []
    by_oracle: dict[str, list[dict[str, Any]]] = {}
    for printing in printing_rows:
        by_oracle.setdefault(str(printing.oracle_id), []).append({
            "scryfall_id": printing.scryfall_id,
            "set_code": printing.set_code,
            "set_name": printing.set_name,
            "collector_number": printing.collector_number,
            "finishes": printing.finishes,
            "released_at": printing.released_at.isoformat() if printing.released_at else None,
        })
    results = []
    for row in ranked:
        results.append({
            **row,
            "tracked_printings": by_oracle.get(row["oracle_id"], []),
        })
    return {
        "source": {"oracle_id": source.oracle_id, "name": source.name},
        "candidate_count": len(results),
        "candidates": results,
        "methodology": "Discovery heuristic: shared curated theme terms score 2 points each and complementary mechanical roles score 1.25 points each. Candidates outside the source card's color identity are excluded. Scores are ranking aids, not rules-engine judgments, deck recommendations, adoption measurements, or price forecasts.",
        "universe": "Only cards with refreshed Oracle profiles in the active tracked market universe are eligible. This is not yet the complete MTG catalog.",
    }


@router.get("/synergy-observations")
def get_synergy_observations(
    oracle_id: str = Query(min_length=1, max_length=36),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Read news-triggered relationship observations for either side of a card edge."""
    rows = list(db.scalars(
        select(CardSynergyObservation)
        .where(or_(
            CardSynergyObservation.source_oracle_id == oracle_id,
            CardSynergyObservation.candidate_oracle_id == oracle_id,
        ))
        .order_by(CardSynergyObservation.first_seen_at.desc())
        .limit(limit)
    ).all())
    profile_ids = list({
        profile_id
        for row in rows
        for profile_id in (row.source_oracle_id, row.candidate_oracle_id)
    })
    profiles = list(db.scalars(
        select(CardOracleProfile).where(CardOracleProfile.oracle_id.in_(profile_ids))
    ).all()) if profile_ids else []
    names = {profile.oracle_id: profile.name for profile in profiles}
    return {
        "oracle_id": oracle_id,
        "count": len(rows),
        "observations": [{
            "source_oracle_id": row.source_oracle_id,
            "source_name": names.get(row.source_oracle_id),
            "candidate_oracle_id": row.candidate_oracle_id,
            "candidate_name": names.get(row.candidate_oracle_id),
            "source_event_hash": row.source_event_hash,
            "source_url": row.source_url,
            "source_title": row.source_title,
            "first_seen_at": row.first_seen_at.isoformat(),
            "score": float(row.score),
            "shared_themes": row.shared_themes,
            "complementary_roles": row.complementary_roles,
            "methodology_version": row.methodology_version,
            "observed_at": row.observed_at.isoformat(),
        } for row in rows],
        "note": "These are persisted, first-seen news-triggered relationship hints. They are not verified adoption, market demand, price direction, or forecasts.",
    }
