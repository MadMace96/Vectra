"""Polite parser for EDHREC's undocumented frontend JSON pages.

EDHREC does not publish a stable public API contract. Treat this integration as
best-effort, cache daily snapshots, and label the result as sampled top-list
coverage rather than total Commander adoption.
"""
from __future__ import annotations

import re
from typing import Any


def commander_slug(name: str) -> str:
    value = str(name or "").split(" // ", 1)[0].lower()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    return value.strip("-")


def _walk_cardviews(value: Any):
    if isinstance(value, dict):
        rows = value.get("cardviews")
        if isinstance(rows, list):
            yield from rows
        for key, child in value.items():
            if key != "cardviews":
                yield from _walk_cardviews(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_cardviews(child)


def parse_commander_index(payload: dict[str, Any], limit: int = 40) -> list[dict[str, Any]]:
    candidates = []
    seen: set[str] = set()
    for row in _walk_cardviews(payload):
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "").strip()
        slug = str(row.get("sanitized") or row.get("slug") or commander_slug(name)).strip()
        if not name or not slug or slug in seen:
            continue
        try:
            decks = int(row.get("num_decks") or row.get("inclusion") or 0)
        except (TypeError, ValueError, OverflowError):
            decks = 0
        if decks <= 0:
            continue
        seen.add(slug)
        candidates.append({"name": name, "slug": slug, "num_decks": decks})
    candidates.sort(key=lambda item: item["num_decks"], reverse=True)
    return candidates[:max(1, min(int(limit), 100))]


def parse_commander_adoption(payload: dict[str, Any]) -> tuple[int, dict[str, int]]:
    """Return sampled commander deck count and per-card observed inclusion counts."""
    container = payload.get("container") if isinstance(payload.get("container"), dict) else {}
    json_dict = container.get("json_dict") if isinstance(container.get("json_dict"), dict) else {}
    card = json_dict.get("card") if isinstance(json_dict.get("card"), dict) else {}
    try:
        total_decks = int(card.get("num_decks") or 0)
    except (TypeError, ValueError, OverflowError):
        total_decks = 0

    card_counts: dict[str, int] = {}
    cardlists = json_dict.get("cardlists") if isinstance(json_dict.get("cardlists"), list) else []
    for cardlist in cardlists:
        if not isinstance(cardlist, dict):
            continue
        rows = cardlist.get("cardviews") if isinstance(cardlist.get("cardviews"), list) else []
        for row in rows:
            if not isinstance(row, dict):
                continue
            name = str(row.get("name") or "").strip()
            if not name:
                continue
            try:
                count = max(0, int(row.get("num_decks") or row.get("inclusion") or 0))
                potential = max(0, int(row.get("potential_decks") or 0))
            except (TypeError, ValueError, OverflowError):
                continue
            if total_decks <= 0:
                total_decks = max(total_decks, potential)
            # A card can appear in multiple recommendation categories. Keep the
            # largest category count instead of double-counting the same decks.
            card_counts[name] = max(card_counts.get(name, 0), count)
    return total_decks, card_counts


def aggregate_commander_pages(
    pages: list[tuple[str, str, dict[str, Any]]],
) -> dict[str, dict[str, Any]]:
    """Aggregate sampled inclusion counts; missing cards are zero only within the sampled top lists."""
    total_sampled_decks = 0
    aggregate: dict[str, dict[str, Any]] = {}
    successful_pages = 0
    for slug, commander_name, payload in pages:
        deck_total, counts = parse_commander_adoption(payload)
        if deck_total <= 0:
            continue
        successful_pages += 1
        total_sampled_decks += deck_total
        source_url = "https://edhrec.com/commanders/" + slug
        for name, count in counts.items():
            entry = aggregate.setdefault(name.casefold(), {
                "card_name": name,
                "deck_count": 0,
                "sampled_decks": 0,
                "source_url": source_url,
            })
            entry["deck_count"] += count
            entry["sampled_decks"] += deck_total
            entry["source_url"] = source_url
    for entry in aggregate.values():
        # Use the same total sampled deck denominator for every card. This is a
        # lower-bound observed top-list inclusion rate, not a full EDHREC count.
        entry["sampled_decks"] = total_sampled_decks
        entry["sampled_commander_count"] = successful_pages
    return aggregate
