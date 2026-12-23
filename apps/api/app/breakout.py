from __future__ import annotations

import math
from typing import Any

ORDINARY_BREAKOUT_MIN_PRICE = 0.50
ORDINARY_BREAKOUT_MAX_PRICE = 20.00
MAX_BREAKOUT_CANDIDATES = 15


def _number(value: Any, default: float | None = None) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return parsed if math.isfinite(parsed) else default


def classify_market_segment(signal: dict[str, Any]) -> str:
    """Separate premium collector printings from ordinary market breakouts."""
    premium_finish_terms = {"foil", "etched", "surge", "textured", "gilded"}
    frame_terms = {"showcase", "extendedart", "borderless", "inverted", "etched", "textless"}
    finishes = {str(value).lower() for value in (signal.get("printing_finishes") or [])}
    frames = {str(value).lower().replace("_", "").replace("-", "") for value in (signal.get("printing_frame_effects") or [])}
    promo_types = {str(value).lower() for value in (signal.get("collectible_promo_types") or [])}
    premium = (
        bool(signal.get("is_serialized"))
        or bool(signal.get("is_premium_collectible"))
        or bool(signal.get("printing_promo"))
        or bool(signal.get("collectible_full_art"))
        or bool(signal.get("collectible_variation"))
        or bool(signal.get("collectible_security_stamp"))
        or bool(finishes & premium_finish_terms)
        or bool(frames & frame_terms)
        or bool(promo_types)
        or str(signal.get("price_finish") or "").lower() in premium_finish_terms
    )
    return "premium_collector" if premium else "ordinary"


def score_breakout_potential(signal: dict[str, Any]) -> dict[str, Any]:
    """A transparent ranking heuristic, not a predicted return or probability."""
    result = dict(signal)
    segment = classify_market_segment(result)
    result["market_segment"] = segment
    price = _number(result.get("latest_price"))
    if result.get("status") != "forecast" or price is None or price <= 0:
        result.update({
            "breakout_potential_score": 0.0,
            "breakout_tier": "not_scored",
            "breakout_eligible": False,
            "breakout_reason": "A current positive market price and a valid forecast are required.",
        })
        return result

    if segment == "ordinary" and not (ORDINARY_BREAKOUT_MIN_PRICE <= price <= ORDINARY_BREAKOUT_MAX_PRICE):
        reason = "Ordinary-card breakout lane is limited to {:.2f}–{:.2f} USD; this printing is routed outside that price band.".format(ORDINARY_BREAKOUT_MIN_PRICE, ORDINARY_BREAKOUT_MAX_PRICE)
        result.update({
            "breakout_potential_score": 0.0,
            "breakout_tier": "outside_price_band",
            "breakout_eligible": False,
            "breakout_reason": reason,
        })
        return result

    change7 = _number(result.get("change_7d_pct"), 0.0) or 0.0
    change30 = _number(result.get("change_30d_pct"), 0.0) or 0.0
    acceleration = change7 - change30 / 4.0
    momentum_score = max(0.0, min(100.0, 1.8 * max(change7, 0.0) + 0.55 * max(change30, 0.0) + 0.8 * max(acceleration, 0.0)))
    demand_score = _number(result.get("demand_acceleration_score"))
    demand_score = max(0.0, min(100.0, demand_score)) if demand_score is not None else 0.0

    recent_printings = _number(result.get("recent_printings_365d"))
    supply_fresh = bool(result.get("supply_data_fresh"))
    if supply_fresh and recent_printings is not None:
        supply_score = 75.0 if recent_printings <= 1 else 45.0 if recent_printings == 2 else 15.0
    else:
        supply_score = 35.0

    confidence = max(0.0, min(100.0, _number(result.get("confidence_pct"), 0.0) or 0.0))
    raw_score = 0.50 * momentum_score + 0.20 * demand_score + 0.15 * supply_score + 0.15 * confidence

    sales_count = _number(result.get("sales_count_30d"))
    if sales_count is None:
        liquidity_status, liquidity_factor = "unverified", 0.60
    elif sales_count < 3:
        liquidity_status, liquidity_factor = "thin", 0.20
    elif sales_count < 10:
        liquidity_status, liquidity_factor = "limited", 0.65
    else:
        liquidity_status, liquidity_factor = "supported", 1.0

    reprint_risk = _number(result.get("reprint_risk_score"))
    if reprint_risk is None:
        reprint_risk = 65.0 if supply_fresh and (recent_printings or 0) >= 3 else 25.0 if not supply_fresh else 10.0
    reprint_risk = max(0.0, min(100.0, reprint_risk))
    score = raw_score * liquidity_factor * (1.0 - 0.0035 * reprint_risk)
    anomalous = bool(result.get("price_spike_anomaly"))
    if anomalous:
        score *= 0.10

    tier = "strong" if score >= 65 else "developing" if score >= 45 else "emerging" if score >= 25 else "low_evidence"
    eligible = (
        segment == "ordinary"
        and ORDINARY_BREAKOUT_MIN_PRICE <= price <= ORDINARY_BREAKOUT_MAX_PRICE
        and not anomalous
        and sales_count is not None
        and sales_count >= 3
        and score >= 25
    )
    if anomalous:
        reason = "A price-spike anomaly is flagged; excluded from breakout ranking pending confirmation."
    elif sales_count is not None and sales_count < 3:
        reason = "Fewer than three sales in the last 30 days; thin liquidity prevents promotion."
    elif sales_count is None:
        reason = "Momentum is promising, but 30-day sales depth is unverified; provisional ranking only."
    elif not supply_fresh:
        reason = "Price momentum is present, but supply data is not fresh enough to assess reprint pressure."
    else:
        reason = "Ranked on percentage momentum, acceleration, supply context, confidence, liquidity, and reprint risk."

    result.update({
        "breakout_potential_score": round(score, 2),
        "breakout_tier": tier,
        "breakout_eligible": eligible,
        "breakout_liquidity_status": liquidity_status,
        "breakout_reprint_risk_score": round(reprint_risk, 1),
        "breakout_momentum_score": round(momentum_score, 1),
        "breakout_demand_score": round(demand_score, 1),
        "breakout_supply_score": round(supply_score, 1),
        "breakout_reason": reason,
        "breakout_score_note": "Heuristic ranking score only; not a percentage-return forecast or probability of profit.",
    })
    return result


def select_breakout_candidates(signals: list[dict[str, Any]], per_segment: int = MAX_BREAKOUT_CANDIDATES) -> dict[str, list[dict[str, Any]]]:
    """Return separate printing-level ordinary breakout and premium collector lanes."""
    limit = max(1, min(int(per_segment), MAX_BREAKOUT_CANDIDATES))
    buckets: dict[str, list[dict[str, Any]]] = {"ordinary": [], "premium": [], "provisional": []}
    seen: dict[str, set[str]] = {"ordinary": set(), "premium": set(), "provisional": set()}
    for signal in signals:
        scored = score_breakout_potential(signal)
        if scored.get("status") != "forecast":
            continue
        segment = scored.get("market_segment")
        if segment not in {"ordinary", "premium_collector"}:
            continue
        lane = "premium" if segment == "premium_collector" else "ordinary"
        if segment == "ordinary" and not scored.get("breakout_eligible"):
            if scored.get("breakout_liquidity_status") != "unverified" or scored.get("breakout_potential_score", 0) < 25:
                continue
            lane = "provisional"
        identity = str(scored.get("printing_id") or scored.get("name") or "")
        if not identity or identity in seen[lane]:
            continue
        seen[lane].add(identity)
        buckets[lane].append(scored)
    for lane in buckets:
        buckets[lane].sort(
            key=lambda item: (float(item.get("breakout_potential_score") or 0), float(item.get("confidence_pct") or 0)),
            reverse=True,
        )
        buckets[lane] = buckets[lane][:limit]
    return buckets
