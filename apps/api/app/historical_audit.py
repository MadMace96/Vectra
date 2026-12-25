"""Read-only historical price-move detection and cautious catalyst attribution.

This module deliberately separates observed price movements from explanations.
A matched article is a candidate catalyst, never proof of causation. A catalyst is
"known_before_move" only when Vectra's first-seen timestamp is no later than
the move's starting date; publication timestamps alone do not establish that
Vectra had the information at the time.
"""
from __future__ import annotations

from bisect import bisect_left
from datetime import date, datetime, time, timedelta, timezone
import math
from statistics import median
from typing import Any


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _price(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if math.isfinite(parsed) and parsed > 0 else None


def _date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return _utc(value).date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def price_segment(price: float) -> str:
    if price < 1:
        return "under_1"
    if price < 5:
        return "1_to_5"
    if price < 20:
        return "5_to_20"
    if price < 100:
        return "20_to_100"
    return "100_plus"


def detect_historical_price_moves(
    series_by_printing: dict[str, dict[str, Any]],
    *,
    cutoff: date,
    as_of: date,
    window_days: int = 7,
    min_move_pct: float = 30.0,
    min_start_price: float = 0.25,
    max_events: int = 100,
    outcome_grace_days: int = 3,
) -> list[dict[str, Any]]:
    """Find large, non-overlapping price moves using only observed dated prices.

    For each starting observation, the outcome is the first usable observation
    on/after the target horizon, with a small grace period. Greedy selection
    keeps the largest non-overlapping moves per printing/window so a single
    long trend is not counted as dozens of independent events.
    """
    if window_days < 1 or min_move_pct <= 0 or min_start_price < 0:
        raise ValueError("window_days and min_move_pct must be positive; min_start_price cannot be negative")

    candidates: list[dict[str, Any]] = []
    for series_key, item in series_by_printing.items():
        printing_id = str(item.get("printing_id") or series_key)
        points_by_day: dict[date, dict[str, Any]] = {}
        for raw in item.get("points", []):
            observed_on = _date(raw.get("date") or raw.get("observed_on"))
            value = _price(raw.get("price") or raw.get("raw_price"))
            if observed_on is None or value is None or observed_on < cutoff or observed_on > as_of:
                continue
            # Resolve same-day duplicate finish aliases deterministically.
            existing = points_by_day.get(observed_on)
            finish = str(raw.get("finish") or "")
            preference = 0 if finish == "normal" else 1 if finish in ("nonfoil", "non-foil") else 2
            old_finish = str(existing.get("finish") or "") if existing else ""
            old_preference = 0 if old_finish == "normal" else 1 if old_finish in ("nonfoil", "non-foil") else 2
            if existing is None or preference < old_preference:
                points_by_day[observed_on] = {**raw, "date": observed_on, "price": value}

        points = [points_by_day[day] for day in sorted(points_by_day)]
        dates = [point["date"] for point in points]
        if len(points) < 2:
            continue

        printing_candidates: list[dict[str, Any]] = []
        for index, start in enumerate(points[:-1]):
            start_price = float(start["price"])
            if start_price < min_start_price:
                continue
            target = start["date"] + timedelta(days=window_days)
            outcome_index = bisect_left(dates, target, lo=index + 1)
            if outcome_index >= len(points):
                continue
            outcome = points[outcome_index]
            if outcome["date"] > target + timedelta(days=outcome_grace_days):
                continue
            end_price = float(outcome["price"])
            change_pct = (end_price / start_price - 1.0) * 100.0
            if abs(change_pct) < min_move_pct:
                continue
            printing_candidates.append({
                "printing_id": str(printing_id),
                "card_name": str(item.get("name") or "Unknown card"),
                "set_code": item.get("set_code"),
                "window_days": window_days,
                "direction": "spike" if change_pct > 0 else "dip",
                "start_date": start["date"].isoformat(),
                "end_date": outcome["date"].isoformat(),
                "start_price": round(start_price, 4),
                "end_price": round(end_price, 4),
                "change_pct": round(change_pct, 2),
                "change_usd": round(end_price - start_price, 4),
                "price_segment": price_segment(start_price),
                "finish": str(item.get("finish") or start.get("finish") or "unknown"),
                "source": str(start.get("provider") or "tcgplayer_historical"),
            })

        # Keep the strongest move first, then suppress overlapping windows for
        # this printing. This prevents repeated daily starts from inflating counts.
        printing_candidates.sort(key=lambda row: (-abs(row["change_pct"]), row["start_date"]))
        selected: list[dict[str, Any]] = []
        for candidate in printing_candidates:
            candidate_start = date.fromisoformat(candidate["start_date"])
            candidate_end = date.fromisoformat(candidate["end_date"])
            if any(
                candidate_start < date.fromisoformat(existing["end_date"])
                and candidate_end > date.fromisoformat(existing["start_date"])
                for existing in selected
            ):
                continue
            selected.append(candidate)
        candidates.extend(selected)

    # Balance the capped event sample across price segments and direction so
    # one volatile lane cannot crowd out every other market segment.
    buckets: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for candidate in candidates:
        key = (candidate["price_segment"], candidate["direction"], candidate["finish"])
        buckets.setdefault(key, []).append(candidate)
    for rows in buckets.values():
        rows.sort(key=lambda row: (-abs(row["change_pct"]), row["start_date"], row["card_name"]))

    selected_events: list[dict[str, Any]] = []
    bucket_keys = sorted(buckets)
    while len(selected_events) < max_events:
        added = False
        for key in bucket_keys:
            if buckets[key] and len(selected_events) < max_events:
                selected_events.append(buckets[key].pop(0))
                added = True
        if not added:
            break
    return selected_events


def attach_catalyst_evidence(
    moves: list[dict[str, Any]],
    news_events: list[dict[str, Any]],
    *,
    lookback_days: int = 14,
    after_move_days: int = 3,
) -> list[dict[str, Any]]:
    """Attach matched news as leads and classify whether it was knowable then."""
    by_printing: dict[str, list[dict[str, Any]]] = {}
    for event in news_events:
        first_seen = event.get("first_seen_at")
        published = event.get("published_at")
        if isinstance(first_seen, str):
            try:
                first_seen = datetime.fromisoformat(first_seen.replace("Z", "+00:00"))
            except ValueError:
                first_seen = None
        if isinstance(published, str):
            try:
                published = datetime.fromisoformat(published.replace("Z", "+00:00"))
            except ValueError:
                published = None
        if not isinstance(first_seen, datetime):
            continue
        first_seen = _utc(first_seen)
        published = _utc(published) if isinstance(published, datetime) else None
        matched = event.get("matched_printings") or []
        for ref in matched:
            if isinstance(ref, dict) and ref.get("scryfall_id"):
                by_printing.setdefault(str(ref["scryfall_id"]), []).append({
                    **event,
                    "_first_seen": first_seen,
                    "_published": published,
                })

    enriched: list[dict[str, Any]] = []
    for move in moves:
        start_day = date.fromisoformat(move["start_date"])
        # Daily price dates do not reveal intraday ordering. Require the signal to
        # have been observed before the UTC day begins to avoid same-day leakage.
        start_boundary = datetime.combine(start_day, time.min, tzinfo=timezone.utc)
        earliest = start_boundary - timedelta(days=lookback_days)
        latest = start_boundary + timedelta(days=after_move_days)
        leads = []
        for event in by_printing.get(str(move["printing_id"]), []):
            first_seen = event["_first_seen"]
            published = event["_published"]
            anchor = published or first_seen
            if anchor < earliest or anchor > latest:
                continue
            if published and published.date() > start_day:
                status = "published_after_move"
            elif first_seen > start_boundary or (published and published > start_boundary):
                status = "retrospective_only_not_known_to_vectra"
            else:
                status = "known_before_move"
            leads.append({
                "title": str(event.get("title") or "Untitled research item"),
                "source": str(event.get("source") or "unknown"),
                "category": str(event.get("category") or "uncategorized"),
                "published_at": published.isoformat() if published else None,
                "first_seen_at": first_seen.isoformat(),
                "evidence_status": status,
                "url": event.get("url"),
            })
        leads.sort(key=lambda item: (
            0 if item["evidence_status"] == "known_before_move" else 1,
            item["published_at"] or item["first_seen_at"],
        ))
        enriched.append({
            **move,
            "catalyst_status": (
                "known_before_move" if any(x["evidence_status"] == "known_before_move" for x in leads)
                else "retrospective_leads_only" if leads
                else "no_archived_match"
            ),
            "catalyst_leads": leads[:5],
            "causation_warning": "Matched coverage is incomplete; article mentions are leads, not proof of causation. No archived match does not mean no catalyst existed.",
        })
    return enriched



def attach_market_driver_evidence(
    moves: list[dict[str, Any]],
    driver_observations: list[dict[str, Any]],
    *,
    lookback_days: int = 14,
    after_move_days: int = 3,
) -> list[dict[str, Any]]:
    """Attach timestamped driver observations without leaking late retrievals."""
    by_printing: dict[str, list[dict[str, Any]]] = {}
    for observation in driver_observations:
        printing_id = observation.get("scryfall_id")
        observed_at = observation.get("observed_at")
        retrieved_at = observation.get("retrieved_at")
        if not printing_id or not isinstance(observed_at, datetime) or not isinstance(retrieved_at, datetime):
            continue
        by_printing.setdefault(str(printing_id), []).append({
            **observation,
            "_observed_at": _utc(observed_at),
            "_retrieved_at": _utc(retrieved_at),
        })

    enriched: list[dict[str, Any]] = []
    for move in moves:
        start_day = date.fromisoformat(move["start_date"])
        start_boundary = datetime.combine(start_day, time.min, tzinfo=timezone.utc)
        earliest = start_boundary - timedelta(days=lookback_days)
        latest = start_boundary + timedelta(days=after_move_days)
        evidence = []
        for observation in by_printing.get(str(move["printing_id"]), []):
            observed_at = observation["_observed_at"]
            retrieved_at = observation["_retrieved_at"]
            if observed_at < earliest or observed_at > latest:
                continue
            if observed_at.date() > start_day:
                status = "observed_after_move"
            elif observed_at > start_boundary or retrieved_at > start_boundary:
                status = "retrospective_only_not_known_to_vectra"
            else:
                status = "known_before_move"
            evidence.append({
                "dimension": str(observation.get("dimension") or "unknown"),
                "signal_type": str(observation.get("signal_type") or "unknown"),
                "provider": str(observation.get("provider") or "unknown"),
                "metric_name": str(observation.get("metric_name") or "unknown"),
                "metric_value": observation.get("metric_value"),
                "metric_unit": observation.get("metric_unit"),
                "normalized_score": observation.get("normalized_score"),
                "confidence": observation.get("confidence"),
                "observed_at": observed_at.isoformat(),
                "retrieved_at": retrieved_at.isoformat(),
                "evidence_status": status,
                "source_url": observation.get("source_url"),
                "metadata": observation.get("metadata_json") if isinstance(observation.get("metadata_json"), dict) else {},
            })
        evidence.sort(key=lambda item: (
            0 if item["evidence_status"] == "known_before_move" else 1,
            -(float(item["confidence"]) if item["confidence"] is not None else 0.0),
            item["observed_at"],
        ))
        enriched.append({
            **move,
            "driver_evidence_status": (
                "known_before_move" if any(x["evidence_status"] == "known_before_move" for x in evidence)
                else "retrospective_leads_only" if evidence
                else "no_archived_driver_match"
            ),
            "driver_evidence": evidence[:5],
            "driver_evidence_warning": "Driver observations are contextual evidence, not proof of causation. Late retrievals are excluded from what Vectra could have known at the time.",
        })
    return enriched


def summarize_historical_moves(
    moves: list[dict[str, Any]],
    *,
    printings_checked: int,
    price_points_loaded: int,
    cutoff: date,
    as_of: date,
    window_days: int,
    min_move_pct: float,
) -> dict[str, Any]:
    """Return compact segment/direction and evidence coverage summaries."""
    grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for move in moves:
        grouped.setdefault((move["price_segment"], move["direction"], move.get("finish", "unknown")), []).append(move)
    breakdown = [
        {
            "price_segment": segment,
            "direction": direction,
            "finish": finish,
            "events": len(rows),
            "median_change_pct": round(median([row["change_pct"] for row in rows]), 2),
            "mean_change_pct": round(sum(row["change_pct"] for row in rows) / len(rows), 2),
            "known_catalyst_share_pct": round(
                sum(1 for row in rows if row.get("catalyst_status") == "known_before_move") / len(rows) * 100, 1
            ),
        }
        for (segment, direction, finish), rows in sorted(grouped.items())
    ]
    return {
        "status": "observations_available" if moves else "insufficient_historical_moves",
        "period": {"from": cutoff.isoformat(), "through": as_of.isoformat()},
        "window_days": window_days,
        "minimum_absolute_move_pct": min_move_pct,
        "printings_checked": printings_checked,
        "price_points_loaded": price_points_loaded,
        "moves_returned": len(moves),
        "spikes": sum(1 for row in moves if row["direction"] == "spike"),
        "dips": sum(1 for row in moves if row["direction"] == "dip"),
        "known_catalyst_matches": sum(1 for row in moves if row.get("catalyst_status") == "known_before_move"),
        "retrospective_only_matches": sum(1 for row in moves if row.get("catalyst_status") == "retrospective_leads_only"),
        "no_archived_match": sum(1 for row in moves if row.get("catalyst_status") == "no_archived_match"),
        "segment_direction_breakdown": breakdown,
        "coverage_warning": "This report only covers tracked market printings with imported TCGplayer USD retail history. It is not a complete MTG market census; missing history is not interpreted as zero movement.",
        "method": "Descriptive historical event detection, not a forecast backtest. Moves use the first usable observation on/after the selected horizon, with at most three days of grace. Overlapping windows for the same printing are suppressed. Catalyst links are matched research leads; only first-seen-before-move events are classified as knowable by Vectra. Publication dates alone do not establish historical availability to Vectra. Price changes do not establish causation or executable liquidity.",
    }
