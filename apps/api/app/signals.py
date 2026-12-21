from __future__ import annotations

from datetime import date
from math import exp, sqrt
from statistics import pstdev
from typing import Any


def _pct_change(old: float | None, new: float | None) -> float | None:
    if old is None or new is None or old <= 0:
        return None
    return (new / old - 1.0) * 100.0


def _nearest_price(points: list[dict[str, Any]], target: date) -> float | None:
    eligible = [point for point in points if point["date"] <= target and point["price"] is not None]
    return eligible[-1]["price"] if eligible else None


def evaluate_price_series(name: str, points: list[dict[str, Any]], today: date) -> dict[str, Any]:
    clean = sorted(
        [{"date": p["date"], "price": float(p["price"])} for p in points if p.get("price") is not None and float(p["price"]) > 0],
        key=lambda item: item["date"],
    )
    if not clean:
        return {"name": name, "status": "insufficient_data", "reason": "No valid market observations yet."}

    latest = clean[-1]["price"]
    latest_date = clean[-1]["date"]
    start_date = clean[0]["date"]
    age_days = (latest_date - start_date).days
    if len(clean) < 7 or age_days < 6:
        return {
            "name": name,
            "status": "insufficient_data",
            "latest_price": round(latest, 2),
            "observations": len(clean),
            "history_days": age_days + 1,
            "reason": "At least 7 observations across 7 calendar days are required before a directional forecast is shown.",
        }

    p7 = _nearest_price(clean, latest_date.fromordinal(latest_date.toordinal() - 7))
    p30 = _nearest_price(clean, latest_date.fromordinal(latest_date.toordinal() - 30))
    change7 = _pct_change(p7, latest)
    change30 = _pct_change(p30, latest) if p30 is not None else None

    returns = []
    for previous, current in zip(clean, clean[1:]):
        if previous["price"] > 0:
            returns.append((current["price"] / previous["price"] - 1) * 100)
    volatility = pstdev(returns) if len(returns) > 1 else 0.0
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

    consistency = 1.0 if change30 is None or change7 == 0 or change30 == 0 or (change7 > 0) == (change30 > 0) else 0.55
    history_factor = min(1.0, len(clean) / 30.0)
    volatility_factor = 1.0 / (1.0 + volatility / 10.0)
    confidence = round(max(10, min(85, 25 + 35 * history_factor * consistency * volatility_factor)))

    drivers = []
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
        "volatility_pct": round(volatility, 1),
        "confidence_pct": confidence,
        "observations": len(clean),
        "history_days": age_days + 1,
        "as_of": latest_date.isoformat(),
        "drivers": drivers,
        "method": "Momentum + trend agreement, adjusted for observed volatility. Not machine learning; no catalyst or supply data included.",
    }
