from __future__ import annotations

import math
from typing import Any

from app.breakout import classify_market_segment


def _num(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _pullback(signal: dict[str, Any]) -> float:
    drawdown = _num(signal.get("drawdown_from_90d_high_pct"))
    return max(0.0, -drawdown) if drawdown is not None else 0.0


def score_dip_recovery(signal: dict[str, Any]) -> dict[str, Any]:
    """Rank recoverable pullbacks; never call a price-only watch an executable buy."""
    result = dict(signal)
    segment = classify_market_segment(result)
    price = _num(result.get("latest_price"))
    change7, change30, change90 = (_num(result.get(key)) for key in ("change_7d_pct", "change_30d_pct", "change_90d_pct"))
    pullback = _pullback(result)
    recent_prints = _num(result.get("recent_printings_365d"))
    quality = _num(result.get("price_data_quality_score"))
    confidence = max(0.0, min(100.0, _num(result.get("confidence_pct")) or 0.0))
    rank = _num(result.get("edhrec_rank"))
    fresh_supply = bool(result.get("supply_data_fresh"))
    reprint_overhang = fresh_supply and recent_prints is not None and recent_prints >= 3 and change30 is not None and change30 < 0 and change90 is not None and change90 < 0
    resilient_trend = change90 is not None and change90 > 0 and change30 is not None and change30 > -5
    early_recovery = change30 is not None and change30 > 0 and change90 is not None and change90 > -10
    eligible = (
        result.get("status") == "forecast" and segment == "ordinary" and price is not None and price > 0
        and change7 is not None and change7 < 0 and pullback >= 8
        and (resilient_trend or early_recovery) and not reprint_overhang
    )
    if not eligible:
        result.update({"dip_recovery_score": 0.0, "dip_recovery_eligible": False})
        return result

    discount_score = min(100.0, pullback * 3.0)
    trend_score = 80.0 if resilient_trend else 55.0
    demand_score = 85.0 if rank is not None and rank <= 1000 else 70.0 if rank is not None and rank <= 5000 else 45.0
    supply_score = 85.0 if fresh_supply and recent_prints is not None and recent_prints <= 1 else 55.0 if fresh_supply else 30.0
    quality_score = max(0.0, min(100.0, quality if quality is not None else 35.0))
    score = 0.30 * discount_score + 0.25 * trend_score + 0.20 * demand_score + 0.15 * supply_score + 0.10 * confidence
    score *= 0.70 + 0.003 * quality_score
    evidence = "Strong 90-day trend resilience" if resilient_trend else "30-day trend is improving, but 90-day recovery is not yet established"
    demand = "EDHREC popularity proxy is strong" if rank is not None and rank <= 1000 else "Demand evidence is incomplete or not independently verified"
    supply = "No more than one recent printing is recorded" if fresh_supply and recent_prints is not None and recent_prints <= 1 else "Supply data is incomplete; reprint pressure remains uncertain"
    result.update({
        "dip_recovery_score": round(score, 1),
        "dip_recovery_eligible": True,
        "dip_recovery_status": "watch_only",
        "dip_recovery_pullback_pct": round(pullback, 1),
        "dip_recovery_reason": f"{pullback:.1f}% below its 90-day high. {evidence}. {demand}. {supply}. Price history quality: {quality_score:.0f}/100. Transaction depth is not connected, so this is a watchlist candidate—not a buy instruction.",
    })
    return result


def score_spike_exit(signal: dict[str, Any]) -> dict[str, Any]:
    """Flag extended rallies for exit review; price moves alone do not prove sellability."""
    result = dict(signal)
    segment = classify_market_segment(result)
    price = _num(result.get("latest_price"))
    change7, change30 = _num(result.get("change_7d_pct")), _num(result.get("change_30d_pct"))
    drawdown = _num(result.get("drawdown_from_90d_high_pct"))
    near_high = drawdown is not None and abs(drawdown) <= 8.0
    rapid_rise = (change7 is not None and change7 >= 20.0) or (change7 is not None and change7 >= 12.0 and change30 is not None and change30 >= 20.0)
    anomaly = bool(result.get("price_spike_anomaly"))
    eligible = result.get("status") == "forecast" and price is not None and price > 0 and rapid_rise and not anomaly
    if not eligible:
        result.update({"spike_exit_score": 0.0, "spike_exit_eligible": False})
        return result
    momentum = min(100.0, max(0.0, (change7 or 0.0) * 2.2 + max(change30 or 0.0, 0.0) * 0.35))
    extension = 90.0 if near_high else 55.0 if drawdown is not None and abs(drawdown) <= 18 else 25.0
    confidence = max(0.0, min(100.0, _num(result.get("confidence_pct")) or 0.0))
    supply = _num(result.get("recent_printings_365d"))
    supply_risk = 80.0 if result.get("supply_data_fresh") and supply is not None and supply >= 2 else 45.0 if result.get("supply_data_fresh") else 25.0
    score = 0.45 * momentum + 0.25 * extension + 0.15 * supply_risk + 0.15 * confidence
    result.update({
        "spike_exit_score": round(score, 1),
        "spike_exit_eligible": True,
        "spike_exit_status": "exit_review_only",
        "spike_exit_near_90d_high": near_high,
        "spike_exit_reason": f"Recent rally: {change7:+.1f}% over 7 days" + (f" and {change30:+.1f}% over 30 days" if change30 is not None else "") + (". Price is near its 90-day high." if near_high else ". Price is not confirmed near its 90-day high.") + (" Recent printing activity adds supply risk." if supply_risk >= 80 else " Supply pressure is not fully verified.") + " Transaction volume and executable bids are unavailable; review an exit only if you hold this printing, and do not assume the quoted price is realizable.",
    })
    return result


def select_trade_watchlists(signals: list[dict[str, Any]], limit: int = 15) -> dict[str, list[dict[str, Any]]]:
    """Market-wide card-level dip and spike watchlists, with premium printings isolated."""
    cap = max(1, min(int(limit), 15))
    groups: dict[str, list[dict[str, Any]]] = {"buy_the_dip": [], "sell_on_spike": [], "premium_spike_exit": []}
    best: dict[str, dict[str, dict[str, Any]]] = {key: {} for key in groups}
    for signal in signals:
        if signal.get("status") != "forecast":
            continue
        segment = classify_market_segment(signal)
        dip = score_dip_recovery(signal)
        spike = score_spike_exit(signal)
        if dip.get("dip_recovery_eligible"):
            lane = "buy_the_dip"
            score_key = "dip_recovery_score"
            candidate = dip
        elif spike.get("spike_exit_eligible"):
            lane = "premium_spike_exit" if segment == "premium_collector" else "sell_on_spike"
            score_key = "spike_exit_score"
            candidate = spike
        else:
            continue
        identity = str(signal.get("oracle_id") or signal.get("printing_id") or signal.get("name") or "")
        current = best[lane].get(identity)
        if current is None or float(candidate.get(score_key) or 0) > float(current.get(score_key) or 0):
            best[lane][identity] = candidate
    for lane in groups:
        score_key = "dip_recovery_score" if lane == "buy_the_dip" else "spike_exit_score"
        groups[lane] = sorted(best[lane].values(), key=lambda row: float(row.get(score_key) or 0), reverse=True)[:cap]
    return groups
