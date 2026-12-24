from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import math
from statistics import pstdev
from typing import Any


def _pct_change(old: float | None, new: float | None) -> float | None:
    if old is None or new is None or old <= 0:
        return None
    return (new / old - 1.0) * 100.0


def _nearest_price(
    points: list[dict[str, Any]], target: date, max_age_days: int = 7,
) -> float | None:
    eligible = [point for point in points if point["date"] <= target and point["price"] is not None]
    if not eligible:
        return None
    nearest = eligible[-1]
    if (target - nearest["date"]).days > max_age_days:
        return None
    return nearest["price"]


def _canonical_price_points(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse duplicate calendar dates deterministically, preferring the latest capture."""
    selected: dict[date, tuple[tuple[float, str, float], dict[str, Any]]] = {}
    for point in points:
        raw_date, raw_price = point.get("date"), point.get("price")
        if raw_date is None or raw_price is None:
            continue
        try:
            day = raw_date.date() if isinstance(raw_date, datetime) else raw_date
            if isinstance(day, str):
                day = date.fromisoformat(day[:10])
            price = float(raw_price)
        except (TypeError, ValueError, OverflowError):
            continue
        if not isinstance(day, date) or not math.isfinite(price) or price <= 0:
            continue

        captured_at = point.get("captured_at")
        capture_rank = float("-inf")
        if isinstance(captured_at, datetime):
            normalized = captured_at.replace(tzinfo=timezone.utc) if captured_at.tzinfo is None else captured_at.astimezone(timezone.utc)
            capture_rank = normalized.timestamp()
        elif isinstance(captured_at, str):
            try:
                parsed = datetime.fromisoformat(captured_at.replace("Z", "+00:00"))
                normalized = parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
                capture_rank = normalized.timestamp()
            except (TypeError, ValueError, OverflowError):
                pass

        # Provider and price provide a stable tie-breaker for legacy points
        # without capture timestamps; input ordering never decides the winner.
        rank = (capture_rank, str(point.get("provider") or ""), price)
        candidate = (rank, {"date": day, "price": price})
        current = selected.get(day)
        if current is None or rank > current[0]:
            selected[day] = candidate

    return [selected[day][1] for day in sorted(selected)]


DIRECTIONAL_WATCH_THRESHOLD_PCT = 2.0
STRONG_DIRECTIONAL_FORECAST_THRESHOLD_PCT = 4.0


def classify_market_opportunity(signal: dict[str, Any]) -> dict[str, Any]:
    """Attach an explainable opportunity bucket and conservative dip taxonomy.

    The 2% threshold creates an explicitly lower-conviction early-watch tier;
    it does not change the underlying projected return or imply calibrated odds.
    """
    if signal.get("status") != "forecast":
        return signal

    try:
        projected = float(signal.get("projected_change_pct") or 0)
    except (TypeError, ValueError, OverflowError):
        projected = 0.0
    if not math.isfinite(projected):
        projected = 0.0

    total_prints = signal.get("printings_count")
    recent_prints = signal.get("recent_printings_365d")
    try:
        total_prints = int(total_prints) if total_prints is not None else None
        recent_prints = int(recent_prints) if recent_prints is not None else None
    except (TypeError, ValueError, OverflowError):
        total_prints, recent_prints = None, None
    if total_prints is not None and total_prints > 0:
        signal["printing_count_tier"] = (
            "very_high" if total_prints >= 25 else
            "high" if total_prints >= 12 else
            "moderate" if total_prints >= 5 else "low"
        )
        signal["recent_printings_share_pct"] = round((recent_prints or 0) / total_prints * 100.0, 1)
    else:
        signal["printing_count_tier"] = "unknown"
        signal["recent_printings_share_pct"] = None

    # Keep Oracle-level interest and supply context separate from the price
    # of this specific printing. These descriptive bands are not a causal
    # valuation model and are not used as a standalone buy/sell score.
    signal["supply_demand_profile"] = "insufficient_evidence"
    if bool(signal.get("supply_data_fresh")) and total_prints is not None and total_prints > 0:
        try:
            rank = int(signal.get("edhrec_rank")) if signal.get("edhrec_rank") is not None else None
            current_price = float(signal.get("latest_price") or 0)
        except (TypeError, ValueError, OverflowError):
            rank, current_price = None, 0.0
        if rank is not None and rank <= 1000 and total_prints >= 25:
            if current_price >= 10.0:
                signal["supply_demand_profile"] = "high_interest_premium_many_printings"
            elif current_price <= 5.0:
                signal["supply_demand_profile"] = "high_interest_low_price_many_printings"
            else:
                signal["supply_demand_profile"] = "high_interest_many_printings"
        elif rank is not None and rank <= 1000 and total_prints <= 5:
            signal["supply_demand_profile"] = "high_interest_few_printings"

    if projected >= DIRECTIONAL_WATCH_THRESHOLD_PCT:
        direction = "upside"
        forecast_tier = (
            "directional_forecast"
            if projected >= STRONG_DIRECTIONAL_FORECAST_THRESHOLD_PCT
            else "early_watch"
        )
        dip_type = None
        dip_explanation = None
    elif projected <= -DIRECTIONAL_WATCH_THRESHOLD_PCT:
        direction = "downside"
        forecast_tier = (
            "directional_forecast"
            if projected <= -STRONG_DIRECTIONAL_FORECAST_THRESHOLD_PCT
            else "early_watch"
        )
        change_7d = signal.get("change_7d_pct")
        change_30d = signal.get("change_30d_pct")
        change_90d = signal.get("change_90d_pct")
        supply_fresh = bool(signal.get("supply_data_fresh"))
        try:
            high_value = float(signal.get("latest_price") or 0) >= 10.0
            edhrec_rank = int(signal.get("edhrec_rank")) if signal.get("edhrec_rank") is not None else None
        except (TypeError, ValueError, OverflowError):
            high_value, edhrec_rank = False, None

        # Multiple printings are evidence of additional supply, not print-run
        # size. Require sustained price weakness before calling it an overhang.
        if (
            supply_fresh and recent_prints is not None and recent_prints >= 3
            and change_30d is not None and change_30d < 0
            and change_90d is not None and change_90d < 0
        ):
            dip_type = "sustained_reprint_overhang_watch"
            dip_explanation = (
                "Three or more distinct printings appeared in the last 365 days, "
                "while both 30-day and 90-day price trends are negative. This is "
                "consistent with sustained supply pressure, but printing counts "
                "do not reveal print-run size or prove causation."
            )
        elif (
            supply_fresh and recent_prints is not None and recent_prints >= 3
        ):
            dip_type = "multiple_recent_printings"
            dip_explanation = (
                "Three or more distinct printings appeared in the last 365 days. "
                "This is a supply-pressure warning only; price persistence and "
                "demand absorption are not yet established."
            )
        elif (
            supply_fresh and recent_prints is not None and recent_prints <= 1
            and high_value and edhrec_rank is not None and edhrec_rank <= 1000
            and change_7d is not None and change_30d is not None and change_90d is not None
            and change_7d < 0 < change_30d and change_90d > 0
        ):
            dip_type = "high_demand_pullback_watch"
            drawdown = signal.get("drawdown_from_90d_high_pct")
            range_position = signal.get("range_position_90d_pct")
            price_context = ""
            try:
                drawdown_value = float(drawdown) if drawdown is not None else None
                position_value = float(range_position) if range_position is not None else None
                if drawdown_value is not None and math.isfinite(drawdown_value):
                    price_context += f" The current price is {abs(drawdown_value):.1f}% below its 90-day high."
                if position_value is not None and math.isfinite(position_value):
                    price_context += f" It is at {position_value:.1f}% of its 90-day low-to-high range."
                elif signal.get("price_range_90d_status") in {"sparse", "partial"}:
                    price_context += " The 90-day range lacks enough observations to assess discount depth."
            except (TypeError, ValueError, OverflowError):
                price_context = ""
            dip_explanation = (
                "A $10+ card with a strong EDHREC popularity proxy is pulling "
                "back within positive 30-day and 90-day trends, with no more "
                "than one recent printing recorded. Many lifetime printings "
                "alone do not invalidate demand resilience." + price_context +
                " This is a watchlist candidate, not a buy signal."
            )
        elif (
            change_7d is not None and change_30d is not None and change_90d is not None
            and change_7d < 0 < change_30d and change_90d < 0
        ):
            dip_type = "recovery_attempt_watch"
            dip_explanation = (
                "The 30-day trend has turned positive, but the 90-day trend "
                "remains negative and the latest 7-day move has weakened. "
                "This may be an early recovery attempt, not yet a confirmed "
                "high-demand pullback or a buying opportunity."
            )
        elif (
            supply_fresh and recent_prints is not None and recent_prints >= 1
            and change_30d is not None and change_30d < 0
        ):
            dip_type = "recent_reprint_pressure"
            dip_explanation = (
                "At least one distinct printing appeared in the last 365 days "
                "and the 30-day price trend is negative. Added supply may be "
                "contributing, but the relationship is not proven."
            )
        elif (
            change_7d is not None and change_30d is not None and change_90d is not None
            and change_7d < 0 and change_30d < 0 < change_90d
        ):
            dip_type = "longer_term_recovery_watch"
            dip_explanation = (
                "The recent 7-day and 30-day trends are negative, but the "
                "90-day trend remains positive. This may be a pullback within "
                "a longer recovery rather than a structural decline."
            )
        elif change_7d is not None and change_30d is not None and change_7d < 0 < change_30d:
            dip_type = "short_term_pullback"
            dip_explanation = "The short-term price is falling while the 30-day trend remains positive; demand resilience still needs confirmation."
        elif change_30d is not None and change_30d < 0:
            dip_type = "persistent_downtrend"
            dip_explanation = "The 30-day trend is negative and recovery evidence is not established."
        else:
            dip_type = "unclassified_decline"
            dip_explanation = "The decline does not yet have enough trend or supply evidence for a stronger classification."
    else:
        direction = "watch"
        forecast_tier = "neutral_watch"
        dip_type = None
        dip_explanation = None

    signal["signal"] = (
        "upside_watch" if direction == "upside"
        else "downside_watch" if direction == "downside"
        else "neutral"
    )
    signal["forecast_tier"] = forecast_tier
    signal["directional_watch_threshold_pct"] = DIRECTIONAL_WATCH_THRESHOLD_PCT
    try:
        confidence = max(0.0, min(100.0, float(signal.get("confidence_pct") or 0)))
    except (TypeError, ValueError, OverflowError):
        confidence = 0.0
    signal["opportunity_direction"] = direction
    signal["dip_type"] = dip_type
    signal["dip_explanation"] = dip_explanation
    # A transparent ranking heuristic, not a probability of profit.
    signal["impact_score"] = round(abs(projected) * confidence / 100.0, 3)
    return signal


def select_market_candidates(signals: list[dict[str, Any]], per_direction: int = 15) -> dict[str, list[dict[str, Any]]]:
    """Select distinct Oracle cards into balanced, confidence-weighted directional lists."""
    limit = max(1, min(int(per_direction), 15))
    best_by_identity: dict[str, dict[str, Any]] = {}
    for item in signals:
        if item.get("status") != "forecast":
            continue
        if "opportunity_direction" not in item:
            classify_market_opportunity(item)
        direction = item.get("opportunity_direction")
        if direction not in {"upside", "downside"}:
            continue
        # Prefer Oracle identity so alternate printings cannot occupy multiple
        # slots or appear on both sides. Before metadata arrives, retain the
        # exact printing identity rather than guessing from card names.
        identity = str(item.get("oracle_id") or item.get("printing_id") or item.get("name") or "")
        rank = (
            float(item.get("impact_score") or 0),
            float(item.get("confidence_pct") or 0),
            abs(float(item.get("projected_change_pct") or 0)),
        )
        current = best_by_identity.get(identity)
        if current is None:
            best_by_identity[identity] = item
        else:
            current_rank = (
                float(current.get("impact_score") or 0),
                float(current.get("confidence_pct") or 0),
                abs(float(current.get("projected_change_pct") or 0)),
            )
            if rank > current_rank:
                best_by_identity[identity] = item

    buckets: dict[str, list[dict[str, Any]]] = {"upside": [], "downside": []}
    for item in best_by_identity.values():
        buckets[item["opportunity_direction"]].append(item)
    for direction in buckets:
        buckets[direction].sort(
            key=lambda item: (
                item.get("impact_score", 0),
                item.get("confidence_pct", 0),
                abs(item.get("projected_change_pct", 0)),
            ),
            reverse=True,
        )
        buckets[direction] = buckets[direction][:limit]
    return buckets





def detect_price_spike_anomaly(points: list[dict[str, Any]], recent_days: int = 7, reversal_days: int = 3) -> dict[str, Any]:
    """Flag extreme single-observation moves that give back at least half within three days."""
    clean = _canonical_price_points(points)
    if len(clean) < 3:
        return {"detected": False, "reason": None}
    latest_date = clean[-1]["date"]
    recent_cutoff = latest_date - timedelta(days=recent_days)
    for index in range(1, len(clean) - 1):
        previous = clean[index - 1]
        spike = clean[index]
        if spike["date"] < recent_cutoff:
            continue
        previous_price = previous["price"]
        spike_price = spike["price"]
        if previous_price <= 0:
            continue
        move_pct = (spike_price / previous_price - 1.0) * 100.0
        upward = move_pct >= 100.0
        downward = move_pct <= -50.0
        if not (upward or downward):
            continue
        for outcome in clean[index + 1:]:
            if (outcome["date"] - spike["date"]).days > reversal_days:
                break
            if upward:
                reversal_fraction = (spike_price - outcome["price"]) / (spike_price - previous_price)
            else:
                reversal_fraction = (outcome["price"] - spike_price) / (previous_price - spike_price)
            if reversal_fraction >= 0.5 - 1e-9:
                direction = "upward" if upward else "downward"
                reason = (
                    f"A {direction} one-day move of {move_pct:+.1f}% on {spike['date'].isoformat()} "
                    f"gave back at least half its move within {reversal_days} days."
                )
                return {
                    "detected": True,
                    "reason": reason,
                    "spike_date": spike["date"].isoformat(),
                    "spike_change_pct": round(move_pct, 1),
                    "reversal_date": outcome["date"].isoformat(),
                    "reversal_fraction_pct": round(reversal_fraction * 100.0, 1),
                }
    return {"detected": False, "reason": None}


def evaluate_price_series(name: str, points: list[dict[str, Any]], today: date) -> dict[str, Any]:
    clean = _canonical_price_points(points)
    if not clean:
        return {"name": name, "status": "insufficient_data", "reason": "No valid market observations yet."}

    latest = clean[-1]["price"]
    latest_date = clean[-1]["date"]
    start_date = clean[0]["date"]
    age_days = (latest_date - start_date).days
    latest_observation_age_days = (today - latest_date).days
    # A long historical series is not a current market signal when its newest
    # observation is stale. Seven days tolerates brief feed gaps while keeping
    # old prices out of the live shortlist.
    if latest_observation_age_days > 7:
        return {
            "name": name,
            "status": "insufficient_data",
            "latest_price": round(latest, 2),
            "as_of": latest_date.isoformat(),
            "latest_observation_age_days": latest_observation_age_days,
            "price_freshness_status": "stale",
            "observations": len(clean),
            "history_days": age_days + 1,
            "reason": f"Latest market observation is {latest_observation_age_days} days old; a current forecast requires an observation within 7 days.",
        }
    if len(clean) < 7 or age_days < 6:
        return {
            "name": name,
            "status": "insufficient_data",
            "latest_price": round(latest, 2),
            "observations": len(clean),
            "history_days": age_days + 1,
            "reason": "At least 7 observations across 7 calendar days are required before a directional forecast is shown.",
        }

    p7 = _nearest_price(clean, latest_date.fromordinal(latest_date.toordinal() - 7), max_age_days=3)
    p30 = _nearest_price(clean, latest_date.fromordinal(latest_date.toordinal() - 30), max_age_days=7)
    p90 = _nearest_price(clean, latest_date.fromordinal(latest_date.toordinal() - 90), max_age_days=7)
    change7 = _pct_change(p7, latest)
    change30 = _pct_change(p30, latest) if p30 is not None else None
    change90 = _pct_change(p90, latest) if p90 is not None else None

    # A full 90-day range is separate from a 90-day trend anchor. Require
    # both a full time span and at least 30 distinct observation dates so a
    # few isolated points do not masquerade as a reliable trading range.
    range_candidates_90d = [
        point for point in clean
        if point["date"] >= latest_date.fromordinal(latest_date.toordinal() - 89)
    ]
    range_observations_90d = len(range_candidates_90d)
    # The observations inside the 90-day window itself must span the full
    # window. Older history outside the window cannot hide a recent data gap.
    range_span_days = (
        (latest_date - range_candidates_90d[0]["date"]).days
        if range_candidates_90d else 0
    )
    range_span_complete = range_span_days >= 89
    has_full_90d_range = range_span_complete and range_observations_90d >= 30
    range_points_90d = range_candidates_90d if has_full_90d_range else []
    high_90d = max((point["price"] for point in range_points_90d), default=None)
    low_90d = min((point["price"] for point in range_points_90d), default=None)
    range_status_90d = (
        "complete" if has_full_90d_range
        else "sparse" if range_span_complete
        else "partial"
    )
    drawdown_90d = _pct_change(high_90d, latest) if high_90d is not None else None
    range_position_90d = (
        (latest - low_90d) / (high_90d - low_90d) * 100.0
        if high_90d is not None and low_90d is not None and high_90d > low_90d
        else None
    )

    returns = []
    for previous, current in zip(clean, clean[1:]):
        if previous["price"] > 0:
            returns.append((current["price"] / previous["price"] - 1) * 100)
    volatility = pstdev(returns) if len(returns) > 1 else 0.0
    spike_anomaly = detect_price_spike_anomaly(clean)
    momentum7 = change7 or 0.0
    momentum30 = change30 if change30 is not None else momentum7
    acceleration = momentum7 - (momentum30 / 4.0)
    raw_score = 0.52 * momentum7 + 0.33 * (momentum30 / 4.0) + 0.15 * acceleration
    risk_adjusted = raw_score / (1.0 + volatility / 8.0)
    projected_change = max(-25.0, min(25.0, risk_adjusted * 0.45))
    projected_price = latest * (1.0 + projected_change / 100.0)

    if projected_change >= 4.0:
        direction = "upside_watch"
    elif projected_change <= -4.0:
        direction = "downside_watch"
    else:
        direction = "neutral"

    if change7 is None or change30 is None:
        # A missing comparison window is unknown, not evidence of flat momentum.
        consistency = 0.75
    elif change7 == 0 or change30 == 0:
        consistency = 1.0
    else:
        consistency = 1.0 if (change7 > 0) == (change30 > 0) else 0.55
    history_factor = min(1.0, len(clean) / 30.0)
    volatility_factor = 1.0 / (1.0 + volatility / 10.0)
    confidence = round(max(10, min(85, 25 + 35 * history_factor * consistency * volatility_factor)))

    drivers = []
    if change7 is None:
        drivers.append("7-day momentum unavailable because recent history is sparse")
    else:
        drivers.append("7-day momentum " + ("positive" if momentum7 > 0 else "negative" if momentum7 < 0 else "flat"))
    if change30 is not None:
        drivers.append("30-day trend " + ("confirms" if (change30 >= 0) == (momentum7 >= 0) else "diverges from") + " the short-term move")
    if volatility >= 8:
        drivers.append("elevated day-to-day volatility")
    return {
        "name": name,
        "status": "forecast",
        "signal": direction,
        "horizon_days": 30,
        "latest_price": round(latest, 2),
        "projected_price": round(projected_price, 2),
        "projected_change_pct": round(projected_change, 1),
        "change_7d_pct": round(change7, 1) if change7 is not None else None,
        "change_30d_pct": round(change30, 1) if change30 is not None else None,
        "change_90d_pct": round(change90, 1) if change90 is not None else None,
        "price_high_90d": round(high_90d, 2) if high_90d is not None else None,
        "price_low_90d": round(low_90d, 2) if low_90d is not None else None,
        "drawdown_from_90d_high_pct": round(drawdown_90d, 1) if drawdown_90d is not None else None,
        "range_position_90d_pct": round(range_position_90d, 1) if range_position_90d is not None else None,
        "range_observations_90d": range_observations_90d,
        "price_range_90d_status": range_status_90d,
        "volatility_pct": round(volatility, 1),
        "confidence_pct": confidence,
        "observations": len(clean),
        "history_days": age_days + 1,
        "as_of": latest_date.isoformat(),
        "latest_observation_age_days": latest_observation_age_days,
        "price_freshness_status": "fresh",
        "price_spike_anomaly": bool(spike_anomaly.get("detected")),
        "price_spike_anomaly_reason": spike_anomaly.get("reason"),
        "drivers": drivers,
        "method": "Momentum + trend agreement, adjusted for observed volatility. Not machine learning; no catalyst or supply data included.",
    }


def apply_news_catalysts(signal: dict[str, Any], articles: list[dict[str, Any]], card_name: str, today: date, historical_priors: dict[str, dict[str, float]] | None = None) -> dict[str, Any]:
    """Apply small, explainable news adjustments; article mentions are leads, not causal proof."""
    if signal.get("status") != "forecast":
        return signal
    import re
    from datetime import datetime, timezone
    name_key = card_name.casefold().strip()
    impacts: list[dict[str, Any]] = []
    score = 0.0
    seen: set[str] = set()
    for article in articles:
        matched = [str(value).casefold().strip() for value in article.get("matched_cards", [])]
        if name_key not in matched:
            continue
        url = str(article.get("url") or "")
        if url in seen:
            continue
        seen.add(url)
        category = str(article.get("category") or "market_commentary")
        title = str(article.get("title") or "")
        summary = str(article.get("summary") or "")
        searchable = (title + " " + summary).casefold()
        strength = 1.0 if article.get("match_type") == "title_mention" else 0.55
        impact, label = 0.0, "Context only"
        speculative_event = bool(
            re.search(r"\b(could|might|may|possible|potential|speculation|speculate|rumou?r|prediction|upcoming|what if)\b.{0,60}\b(unban|unbanned|banned|ban|reprint)\b", searchable)
            or re.search(r"\b(unban|unbanned|banned|ban|reprint)\b.{0,60}\b(could|might|may|possible|potential|speculation|speculate|rumou?r|prediction|upcoming|what if)\b", searchable)
        )
        if category == "format_change":
            reported_unban = bool(re.search(r"\b(unban|unbanned|unbanning|is now legal|legal again|removed from the banlist)\b", searchable))
            confirmed_ban = bool(re.search(r"\b(was banned|has been banned|is banned|banned in|banned from|banned on)\b", searchable))
            if reported_unban and not speculative_event:
                impact, label = 2.5, "Legality / demand catalyst"
            elif confirmed_ban and not speculative_event:
                impact, label = -2.5, "Legality / demand risk"
        elif category == "reprint_watch":
            confirmed_reprint = bool(re.search(r"\b(reprinted|reprint confirmed|reprint announced|reprint is coming|reprint in)\b", searchable))
            if confirmed_reprint and not speculative_event:
                impact, label = -2.0, "Reprint / supply risk"
        elif category == "commander_demand":
            impact, label = 1.0, "Commander demand watch"
        published = article.get("published_at")
        if published:
            try:
                try:
                    parsed = parsedate_to_datetime(published)
                except (TypeError, ValueError):
                    parsed = datetime.fromisoformat(str(published).replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                age = max(0, (today - parsed.date()).days)
                decay = max(0.25, 1.0 - age / 30.0)
            except (TypeError, ValueError, OverflowError):
                decay = 0.5
        else:
            decay = 0.5
        prior = (historical_priors or {}).get(category)
        historical_adjustment = 0.0
        if prior and prior.get("samples", 0) >= 5:
            # Blend the original explainable catalyst rule with the category's observed
            # prospective 7-day outcome. The empirical component is deliberately bounded.
            historical_adjustment = max(-2.0, min(2.0, float(prior.get("average_change_pct", 0.0)) * 0.2))
            impact = (impact * 0.5) + (historical_adjustment * 0.5)
            label += " · history-calibrated"
        contribution = impact * strength * decay
        score += contribution
        impacts.append({"title": title, "url": url, "source": article.get("source"), "category": category,
                        "label": label, "match_type": article.get("match_type"), "impact_points": round(contribution, 2),
                        "historical_prior": prior if prior and prior.get("samples", 0) >= 5 else None})
    adjustment = max(-3.5, min(3.5, score))
    latest = float(signal["latest_price"])
    price_only_change = float(signal.get("projected_change_pct") or 0)
    adjusted_change = max(-25.0, min(25.0, price_only_change + adjustment))
    signal["price_only_projected_change_pct"] = round(price_only_change, 1)
    signal["news_adjusted_projected_change_pct"] = round(adjusted_change, 1)
    signal["projected_change_pct"] = round(adjusted_change, 1)
    signal["projected_price"] = round(latest * (1 + adjusted_change / 100.0), 2)
    signal["signal"] = "upside_watch" if adjusted_change >= 4 else "downside_watch" if adjusted_change <= -4 else "neutral"
    signal["news_catalyst_score"] = round(adjustment, 2)
    signal["news_catalysts"] = impacts[:5]
    signal["method"] = "Price momentum + trend agreement + conservative, recency-weighted news catalyst adjustment. News is contextual evidence, not causal proof; no sales-volume or inventory data."
    labels = list(dict.fromkeys(item["label"] for item in impacts if item["label"] != "Context only"))
    if impacts:
        signal.setdefault("drivers", []).append("news context: " + (", ".join(labels) if labels else "related mention; directional impact unconfirmed"))
    return signal


def backtest_price_series(name: str, points: list[dict[str, Any]], horizon_days: int = 30) -> dict[str, Any]:
    """Walk-forward evaluation with paired baselines and a bounded target-date tolerance."""
    if horizon_days < 1:
        raise ValueError("horizon_days must be positive")

    clean = _canonical_price_points(points)

    errors: list[float] = []
    zero_change_errors: list[float] = []
    momentum_errors: list[float] = []
    paired_model_errors: list[float] = []
    directional: list[bool] = []
    up_directional: list[bool] = []
    down_directional: list[bool] = []
    momentum_directional: list[bool] = []
    samples: list[dict[str, Any]] = []
    skipped_no_horizon_data = 0
    # Daily data can be sparse; allow at most one week beyond a 30-day target.
    horizon_tolerance_days = max(1, min(7, horizon_days // 4))

    for index in range(6, len(clean)):
        as_of = clean[index]["date"]
        target_date = as_of.fromordinal(as_of.toordinal() + horizon_days)
        latest_allowed_date = target_date.fromordinal(target_date.toordinal() + horizon_tolerance_days)
        future = next(
            (point for point in clean[index + 1:] if target_date <= point["date"] <= latest_allowed_date),
            None,
        )
        if future is None:
            skipped_no_horizon_data += 1
            continue

        forecast = evaluate_price_series(name, clean[:index + 1], as_of)
        if forecast.get("status") != "forecast":
            continue

        actual = (future["price"] / clean[index]["price"] - 1.0) * 100.0
        predicted = float(forecast["projected_change_pct"])
        model_error = abs(predicted - actual)
        zero_error = abs(actual)
        errors.append(model_error)
        zero_change_errors.append(zero_error)

        prior_price = _nearest_price(
            clean[:index + 1],
            as_of.fromordinal(as_of.toordinal() - 7),
        )
        momentum_7d_change = _pct_change(prior_price, clean[index]["price"])
        momentum_baseline = momentum_7d_change * (horizon_days / 7.0) if momentum_7d_change is not None else None
        if momentum_baseline is not None:
            momentum_error = abs(momentum_baseline - actual)
            momentum_errors.append(momentum_error)
            paired_model_errors.append(model_error)
            if abs(actual) >= 0.5 and abs(momentum_baseline) >= 0.5:
                momentum_directional.append((actual > 0) == (momentum_baseline > 0))

        if abs(actual) >= 0.5 and abs(predicted) >= 0.5:
            correct_direction = (actual > 0) == (predicted > 0)
            directional.append(correct_direction)
            (up_directional if predicted > 0 else down_directional).append(correct_direction)

        samples.append({
            "as_of": as_of.isoformat(),
            "as_of_price": round(clean[index]["price"], 4),
            "as_of_volatility_pct": float(forecast.get("volatility_pct") or 0.0),
            "target_date": future["date"].isoformat(),
            "actual_horizon_days": (future["date"] - as_of).days,
            "predicted_change_pct": round(predicted, 1),
            "actual_change_pct": round(actual, 1),
            "absolute_error_pct": round(model_error, 1),
            "momentum_baseline_change_pct": round(momentum_baseline, 1) if momentum_baseline is not None else None,
            "momentum_baseline_error_pct": round(abs(momentum_baseline - actual), 1) if momentum_baseline is not None else None,
        })

    model_mae = sum(errors) / len(errors) if errors else None
    zero_mae = sum(zero_change_errors) / len(zero_change_errors) if zero_change_errors else None
    momentum_mae = sum(momentum_errors) / len(momentum_errors) if momentum_errors else None
    paired_model_mae = sum(paired_model_errors) / len(paired_model_errors) if paired_model_errors else None
    beats_zero = model_mae < zero_mae if model_mae is not None and zero_mae is not None else None
    beats_momentum = paired_model_mae < momentum_mae if paired_model_mae is not None and momentum_mae is not None else None

    minimum_forecasts = 30
    minimum_directional_samples = 20
    if len(errors) < minimum_forecasts:
        reliability_status = "insufficient_sample"
    elif len(directional) < minimum_directional_samples:
        reliability_status = "insufficient_directional_sample"
    elif len(momentum_errors) < minimum_forecasts:
        reliability_status = "insufficient_baseline_sample"
    elif beats_zero and beats_momentum:
        reliability_status = "candidate_for_monitoring"
    else:
        reliability_status = "baseline_not_beaten"

    price_tiers = [
        ("under_1", 0.0, 1.0),
        ("1_to_5", 1.0, 5.0),
        ("5_to_20", 5.0, 20.0),
        ("20_to_100", 20.0, 100.0),
        ("100_plus", 100.0, float("inf")),
    ]
    tier_evaluations = []
    for tier_name, lower, upper in price_tiers:
        tier_samples = [
            sample for sample in samples
            if sample["as_of_price"] >= lower and sample["as_of_price"] < upper
        ]
        tier_model_errors = [sample["absolute_error_pct"] for sample in tier_samples]
        tier_zero_errors = [abs(sample["actual_change_pct"]) for sample in tier_samples]
        paired = [sample for sample in tier_samples if sample["momentum_baseline_error_pct"] is not None]
        tier_momentum_errors = [sample["momentum_baseline_error_pct"] for sample in paired]
        tier_paired_model_errors = [sample["absolute_error_pct"] for sample in paired]
        directional_samples = [
            sample for sample in tier_samples
            if abs(sample["actual_change_pct"]) >= 0.5 and abs(sample["predicted_change_pct"]) >= 0.5
        ]
        tier_model_mae = sum(tier_model_errors) / len(tier_model_errors) if tier_model_errors else None
        tier_zero_mae = sum(tier_zero_errors) / len(tier_zero_errors) if tier_zero_errors else None
        tier_momentum_mae = sum(tier_momentum_errors) / len(tier_momentum_errors) if tier_momentum_errors else None
        tier_paired_model_mae = sum(tier_paired_model_errors) / len(tier_paired_model_errors) if tier_paired_model_errors else None
        tier_beats_zero = tier_model_mae < tier_zero_mae if tier_model_mae is not None and tier_zero_mae is not None else None
        tier_beats_momentum = tier_paired_model_mae < tier_momentum_mae if tier_paired_model_mae is not None and tier_momentum_mae is not None else None
        tier_reliability = (
            "insufficient_sample" if len(tier_samples) < minimum_forecasts
            else "insufficient_directional_sample" if len(directional_samples) < minimum_directional_samples
            else "insufficient_baseline_sample" if len(paired) < minimum_forecasts
            else "candidate_for_monitoring" if tier_beats_zero and tier_beats_momentum
            else "baseline_not_beaten"
        )
        tier_evaluations.append({
            "tier": tier_name,
            "price_floor_usd": lower,
            "price_ceiling_usd": None if upper == float("inf") else upper,
            "evaluated_forecasts": len(tier_samples),
            "directional_samples": len(directional_samples),
            "directional_correct": sum(
                (sample["actual_change_pct"] > 0) == (sample["predicted_change_pct"] > 0)
                for sample in directional_samples
            ),
            "momentum_baseline_samples": len(paired),
            "mean_absolute_error_pct": round(tier_model_mae, 2) if tier_model_mae is not None else None,
            "zero_change_baseline_mae_pct": round(tier_zero_mae, 2) if tier_zero_mae is not None else None,
            "momentum_baseline_mae_pct": round(tier_momentum_mae, 2) if tier_momentum_mae is not None else None,
            "paired_model_mae_vs_momentum_pct": round(tier_paired_model_mae, 2) if tier_paired_model_mae is not None else None,
            "model_beats_zero_change_baseline": tier_beats_zero,
            "model_beats_momentum_baseline": tier_beats_momentum,
            "reliability_status": tier_reliability,
        })

    volatility_regimes = [("low", 0.0, 2.0), ("moderate", 2.0, 5.0), ("high", 5.0, float("inf"))]
    volatility_evaluations = []
    for regime_name, lower, upper in volatility_regimes:
        regime_samples = [sample for sample in samples if lower <= sample["as_of_volatility_pct"] < upper]
        regime_model_errors = [sample["absolute_error_pct"] for sample in regime_samples]
        regime_zero_errors = [abs(sample["actual_change_pct"]) for sample in regime_samples]
        paired = [sample for sample in regime_samples if sample["momentum_baseline_error_pct"] is not None]
        regime_momentum_errors = [sample["momentum_baseline_error_pct"] for sample in paired]
        regime_paired_model_errors = [sample["absolute_error_pct"] for sample in paired]
        regime_directional = [sample for sample in regime_samples if abs(sample["actual_change_pct"]) >= 0.5 and abs(sample["predicted_change_pct"]) >= 0.5]
        regime_model_mae = sum(regime_model_errors) / len(regime_model_errors) if regime_model_errors else None
        regime_zero_mae = sum(regime_zero_errors) / len(regime_zero_errors) if regime_zero_errors else None
        regime_momentum_mae = sum(regime_momentum_errors) / len(regime_momentum_errors) if regime_momentum_errors else None
        regime_paired_model_mae = sum(regime_paired_model_errors) / len(regime_paired_model_errors) if regime_paired_model_errors else None
        regime_beats_zero = regime_model_mae < regime_zero_mae if regime_model_mae is not None and regime_zero_mae is not None else None
        regime_beats_momentum = regime_paired_model_mae < regime_momentum_mae if regime_paired_model_mae is not None and regime_momentum_mae is not None else None
        regime_reliability = (
            "insufficient_sample" if len(regime_samples) < minimum_forecasts
            else "insufficient_directional_sample" if len(regime_directional) < minimum_directional_samples
            else "insufficient_baseline_sample" if len(paired) < minimum_forecasts
            else "candidate_for_monitoring" if regime_beats_zero and regime_beats_momentum
            else "baseline_not_beaten"
        )
        volatility_evaluations.append({
            "regime": regime_name,
            "volatility_floor_pct": lower,
            "volatility_ceiling_pct": None if upper == float("inf") else upper,
            "evaluated_forecasts": len(regime_samples),
            "directional_samples": len(regime_directional),
            "directional_correct": sum((sample["actual_change_pct"] > 0) == (sample["predicted_change_pct"] > 0) for sample in regime_directional),
            "momentum_baseline_samples": len(paired),
            "mean_absolute_error_pct": round(regime_model_mae, 2) if regime_model_mae is not None else None,
            "zero_change_baseline_mae_pct": round(regime_zero_mae, 2) if regime_zero_mae is not None else None,
            "momentum_baseline_mae_pct": round(regime_momentum_mae, 2) if regime_momentum_mae is not None else None,
            "paired_model_mae_vs_momentum_pct": round(regime_paired_model_mae, 2) if regime_paired_model_mae is not None else None,
            "model_beats_zero_change_baseline": regime_beats_zero,
            "model_beats_momentum_baseline": regime_beats_momentum,
            "reliability_status": regime_reliability,
        })

    return {
        "name": name,
        "horizon_days": horizon_days,
        "price_tier_evaluations": tier_evaluations,
        "volatility_regime_evaluations": volatility_evaluations,
        "evaluated_forecasts": len(errors),
        "skipped_no_horizon_data": skipped_no_horizon_data,
        "horizon_tolerance_days": horizon_tolerance_days,
        "directional_samples": len(directional),
        "directional_correct": sum(directional),
        "directional_accuracy_pct": round(sum(directional) / len(directional) * 100, 1) if directional else None,
        "directional_coverage_pct": round(len(directional) / len(errors) * 100, 1) if errors else None,
        "up_directional_samples": len(up_directional),
        "up_directional_correct": sum(up_directional),
        "up_directional_accuracy_pct": round(sum(up_directional) / len(up_directional) * 100, 1) if up_directional else None,
        "down_directional_samples": len(down_directional),
        "down_directional_correct": sum(down_directional),
        "down_directional_accuracy_pct": round(sum(down_directional) / len(down_directional) * 100, 1) if down_directional else None,
        "forecast_error_p80_pct": round(sorted(errors)[max(0, math.ceil(len(errors) * 0.8) - 1)], 2) if errors else None,
        "mean_absolute_error_pct": round(model_mae, 2) if model_mae is not None else None,
        "zero_change_baseline_mae_pct": round(zero_mae, 2) if zero_mae is not None else None,
        "zero_change_mae_lift_pct": round(zero_mae - model_mae, 2) if model_mae is not None and zero_mae is not None else None,
        "momentum_baseline_name": "7-day momentum linear carry-forward",
        "momentum_baseline_samples": len(momentum_errors),
        "momentum_baseline_mae_pct": round(momentum_mae, 2) if momentum_mae is not None else None,
        "paired_model_mae_vs_momentum_pct": round(paired_model_mae, 2) if paired_model_mae is not None else None,
        "momentum_baseline_mae_lift_pct": round(momentum_mae - paired_model_mae, 2) if momentum_mae is not None and paired_model_mae is not None else None,
        "momentum_baseline_directional_samples": len(momentum_directional),
        "momentum_baseline_directional_correct": sum(momentum_directional),
        "momentum_baseline_directional_accuracy_pct": round(sum(momentum_directional) / len(momentum_directional) * 100, 1) if momentum_directional else None,
        "model_beats_zero_change_baseline": beats_zero,
        "model_beats_momentum_baseline": beats_momentum,
        "reliability_status": reliability_status,
        "minimum_forecasts_for_monitoring": minimum_forecasts,
        "minimum_directional_samples_for_monitoring": minimum_directional_samples,
        "minimum_baseline_samples_for_monitoring": minimum_forecasts,
        "recent_samples": samples[-5:],
    }
