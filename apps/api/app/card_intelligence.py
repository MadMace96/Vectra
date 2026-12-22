"""Scryfall-backed MTG gameplay and printing intelligence.

Mechanical roles are transparent text-pattern hints, not rules-engine judgments
or proof that a card is good in a format. The model stores its classifier version
so future improvements can be measured and backtested independently.
"""
import hashlib
import json
import re
from datetime import date, datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.card_intelligence_models import CardCollectibleProfile, CardCulturalSignal, CardOracleProfile, CardOracleSnapshot, CardPrintingProfile, utc_now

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
            "mana_value": card.get("cmc"),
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
