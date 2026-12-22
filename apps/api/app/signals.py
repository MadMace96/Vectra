from __future__ import annotations

from datetime import date
from email.utils import parsedate_to_datetime
import math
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
    """Walk-forward evaluation: each forecast sees only prices available on its as-of date."""
    clean = sorted(
        [{"date": p["date"], "price": float(p["price"])} for p in points if p.get("price") is not None and float(p["price"]) > 0],
        key=lambda item: item["date"],
    )
    errors: list[float] = []
    zero_change_errors: list[float] = []
    momentum_errors: list[float] = []
    directional: list[bool] = []
    up_directional: list[bool] = []
    down_directional: list[bool] = []
    momentum_directional: list[bool] = []
    samples: list[dict[str, Any]] = []
    for index in range(6, len(clean)):
        as_of = clean[index]["date"]
        target_date = as_of.fromordinal(as_of.toordinal() + horizon_days)
        future = next((point for point in clean[index + 1:] if point["date"] >= target_date), None)
        if future is None:
            continue
        forecast = evaluate_price_series(name, clean[:index + 1], as_of)
        if forecast.get("status") != "forecast":
            continue
        actual = (future["price"] / clean[index]["price"] - 1.0) * 100.0
        predicted = float(forecast["projected_change_pct"])
        prior_price = _nearest_price(clean[:index + 1], as_of.fromordinal(as_of.toordinal() - 7))
        momentum_baseline = _pct_change(prior_price, clean[index]["price"])
        errors.append(abs(predicted - actual))
        zero_change_errors.append(abs(actual))
        if momentum_baseline is not None:
            momentum_errors.append(abs(momentum_baseline - actual))
        if abs(actual) >= 0.5 and abs(predicted) >= 0.5:
            correct_direction = (actual > 0) == (predicted > 0)
            directional.append(correct_direction)
            (up_directional if predicted > 0 else down_directional).append(correct_direction)
        if momentum_baseline is not None and abs(actual) >= 0.5 and abs(momentum_baseline) >= 0.5:
            momentum_directional.append((actual > 0) == (momentum_baseline > 0))
        samples.append({
            "as_of": as_of.isoformat(),
            "target_date": future["date"].isoformat(),
            "predicted_change_pct": round(predicted, 1),
            "actual_change_pct": round(actual, 1),
            "absolute_error_pct": round(abs(predicted - actual), 1),
        })
    return {
        "name": name,
        "horizon_days": horizon_days,
        "evaluated_forecasts": len(errors),
        "directional_samples": len(directional),
        "directional_correct": sum(directional),
        "directional_accuracy_pct": round(sum(directional) / len(directional) * 100, 1) if directional else None,
        "up_directional_samples": len(up_directional),
        "up_directional_correct": sum(up_directional),
        "up_directional_accuracy_pct": round(sum(up_directional) / len(up_directional) * 100, 1) if up_directional else None,
        "down_directional_samples": len(down_directional),
        "down_directional_correct": sum(down_directional),
        "down_directional_accuracy_pct": round(sum(down_directional) / len(down_directional) * 100, 1) if down_directional else None,
        "forecast_error_p80_pct": round(sorted(errors)[max(0, math.ceil(len(errors) * 0.8) - 1)], 2) if errors else None,
        "mean_absolute_error_pct": round(sum(errors) / len(errors), 2) if errors else None,
        "zero_change_baseline_mae_pct": round(sum(zero_change_errors) / len(zero_change_errors), 2) if zero_change_errors else None,
        "momentum_baseline_samples": len(momentum_errors),
        "momentum_baseline_mae_pct": round(sum(momentum_errors) / len(momentum_errors), 2) if momentum_errors else None,
        "momentum_baseline_directional_samples": len(momentum_directional),
        "momentum_baseline_directional_correct": sum(momentum_directional),
        "momentum_baseline_directional_accuracy_pct": round(sum(momentum_directional) / len(momentum_directional) * 100, 1) if momentum_directional else None,
        "model_beats_zero_change_baseline": (sum(errors) / len(errors) < sum(zero_change_errors) / len(zero_change_errors)) if errors and zero_change_errors else None,
        "recent_samples": samples[-5:],
    }
