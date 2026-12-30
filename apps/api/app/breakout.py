from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from statistics import mean, median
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


def measure_price_data_quality(points: list[dict[str, Any]], as_of: date | datetime | None = None) -> dict[str, Any]:
    """Measure recency and coverage of the price series without treating observations as sales."""
    current_day = as_of.date() if isinstance(as_of, datetime) else as_of or date.today()
    valid: list[date] = []
    for point in points:
        day = _parse_day(point.get("date"))
        price = _number(point.get("price"))
        if day is not None and price is not None and price > 0 and day <= current_day:
            valid.append(day)
    if not valid:
        return {
            "price_observation_age_days": None,
            "price_observations_7d": 0,
            "price_observations_30d": 0,
            "price_observation_span_30d_days": 0,
            "price_data_quality_score": 0.0,
            "price_data_quality_status": "unavailable",
        }
    latest = max(valid)
    age = max(0, (current_day - latest).days)
    recent7 = [day for day in valid if day >= current_day - timedelta(days=6)]
    recent30 = [day for day in valid if day >= current_day - timedelta(days=29)]
    span = (max(recent30) - min(recent30)).days if len(recent30) > 1 else 0
    recency_score = 100.0 if age <= 1 else 90.0 if age <= 3 else 75.0 if age <= 5 else 60.0 if age <= 7 else 0.0
    coverage_score = 100.0 if len(recent30) >= 20 else 85.0 if len(recent30) >= 14 else 70.0 if len(recent30) >= 10 else 55.0 if len(recent30) >= 7 else 25.0
    span_score = 100.0 if span >= 25 else 85.0 if span >= 20 else 65.0 if span >= 14 else 45.0 if span >= 7 else 15.0
    quality = 0.40 * recency_score + 0.35 * coverage_score + 0.25 * span_score
    status = "strong" if quality >= 85 else "adequate" if quality >= 65 else "limited"
    return {
        "price_observation_age_days": age,
        "price_observations_7d": len(set(recent7)),
        "price_observations_30d": len(set(recent30)),
        "price_observation_span_30d_days": span,
        "price_data_quality_score": round(quality, 1),
        "price_data_quality_status": status,
    }


# Price gaps are evaluated relative to the cheapest credible base printing.
# These are materiality guards, not a fixed card-price cutoff.
CROSS_PRINTING_MIN_ABSOLUTE_GAP_USD = 10.0
CROSS_PRINTING_MIN_RELATIVE_MULTIPLE = 2.5
CROSS_PRINTING_ALT_MIN_PRICE_USD = 10.0
CROSS_PRINTING_ALT_MIN_GAP_USD = 8.0
CROSS_PRINTING_ALT_MIN_MULTIPLE = 3.0


def _is_base_finish(signal: dict[str, Any]) -> bool:
    return str(signal.get("price_finish") or "").strip().casefold() in {"normal", "nonfoil", "non-foil"}


def _has_material_price_gap(price: float, base_price: float) -> bool:
    if base_price <= 0 or price <= base_price:
        return False
    gap = price - base_price
    multiple = price / base_price
    return (
        gap >= CROSS_PRINTING_MIN_ABSOLUTE_GAP_USD
        and multiple >= CROSS_PRINTING_MIN_RELATIVE_MULTIPLE
    ) or (
        price >= CROSS_PRINTING_ALT_MIN_PRICE_USD
        and gap >= CROSS_PRINTING_ALT_MIN_GAP_USD
        and multiple >= CROSS_PRINTING_ALT_MIN_MULTIPLE
    )


def apply_cross_printing_relationships(signals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compare observed printings of each Oracle card and identify lagging premium demand.

    The input includes known active market printings for the Oracle identities in
    the current analysis window, not every Scryfall catalog printing. Classification
    is exact-printing-level and price-relative; finish/treatment labels alone do
    not make a printing premium.
    """
    enriched = [dict(item) for item in signals]
    by_oracle: dict[str, list[dict[str, Any]]] = {}
    for item in enriched:
        oracle_id = str(item.get("oracle_id") or "")
        if oracle_id:
            by_oracle.setdefault(oracle_id, []).append(item)

    for oracle_id, rows in by_oracle.items():
        base_rows = [
            row for row in rows
            if _is_base_finish(row)
            and _number(row.get("latest_price")) is not None
            and (_number(row.get("latest_price")) or 0) > 0
            and (_number(row.get("price_data_quality_score"), 0.0) or 0.0) >= 65
            and _number(row.get("price_observation_age_days"), 99.0) <= 3
            and not row.get("price_spike_anomaly")
        ]
        base = min(base_rows, key=lambda row: float(row["latest_price"])) if base_rows else None
        base_price = float(base["latest_price"]) if base else None
        for row in rows:
            price = _number(row.get("latest_price"))
            hard_premium = bool(row.get("is_serialized")) or bool(row.get("is_premium_collectible"))
            gap = price - base_price if price is not None and base_price is not None else None
            multiple = price / base_price if price is not None and base_price and base_price > 0 else None
            candidate_price_is_credible = (
                (_number(row.get("price_data_quality_score"), 0.0) or 0.0) >= 65
                and (_number(row.get("price_observation_age_days"), 99.0) or 99.0) <= 3
                and not row.get("price_spike_anomaly")
            )
            material_gap = bool(
                price is not None and base_price is not None
                and (row.get("printing_variant_id") or f"{row.get('printing_id')}:{row.get('price_finish')}") != ((base or {}).get("printing_variant_id") or f"{(base or {}).get('printing_id')}:{(base or {}).get('price_finish')}")
                and candidate_price_is_credible
                and _has_material_price_gap(price, base_price)
            )
            premium = hard_premium or material_gap
            row["market_segment"] = "premium_collector" if premium else "ordinary"
            row["printing_comparison_status"] = "known_active_market_peers" if base is not None and len(rows) > 1 and row.get("printing_comparison_scope") == "all_known_active_market_printings" else "observed_peer_comparison" if base is not None and len(rows) > 1 else "insufficient_observed_printings"
            row["cross_printing_base_price"] = round(base_price, 4) if base_price is not None else None
            row["cross_printing_base_printing_id"] = base.get("printing_id") if base else None
            row["cross_printing_price_gap_usd"] = round(gap, 4) if gap is not None else None
            row["cross_printing_price_multiple"] = round(multiple, 3) if multiple is not None else None
            row["printing_classification_basis"] = (
                "explicit_serialized_or_scarce_collectible" if hard_premium
                else "material_cross_printing_price_gap" if material_gap
                else "base_or_no_material_gap"
            )
            row.setdefault("cross_printing_lag_status", "not_confirmed")

        # Demand propagation is a separate discovery signal, not a price forecast.
        if base is None:
            continue
        base_change7 = _number(base.get("change_7d_pct"))
        base_change30 = _number(base.get("change_30d_pct"))
        base_quality = _number(base.get("price_data_quality_score"), 0.0) or 0.0
        for row in rows:
            if row.get("market_segment") != "premium_collector" or (row.get("printing_variant_id") or f"{row.get('printing_id')}:{row.get('price_finish')}") == (base.get("printing_variant_id") or f"{base.get('printing_id')}:{base.get('price_finish')}"):
                continue
            price = _number(row.get("latest_price"))
            change7 = _number(row.get("change_7d_pct"))
            change30 = _number(row.get("change_30d_pct"))
            quality = _number(row.get("price_data_quality_score"), 0.0) or 0.0
            if price is None or change7 is None or base_change7 is None:
                continue
            base_acceleration = max(0.0, base_change7) + 0.25 * max(0.0, base_change30 or 0.0)
            premium_lag = max(0.0, base_change7 - change7)
            eligible = (
                (base_change7 >= 8.0 or (base_change30 is not None and base_change30 >= 15.0))
                and change7 < 15.0
                and premium_lag >= 5.0
                and quality >= 65
                and base_quality >= 65
                and not row.get("price_spike_anomaly")
                and not base.get("price_spike_anomaly")
            )
            score = min(100.0, 2.0 * base_acceleration + 1.5 * premium_lag)
            row["cross_printing_base_change_7d_pct"] = base_change7
            row["cross_printing_base_change_30d_pct"] = base_change30
            row["cross_printing_premium_change_7d_pct"] = change7
            row["cross_printing_lag_score"] = round(score, 1)
            row["cross_printing_lag_status"] = "lagging_opportunity" if eligible else "not_confirmed"
            row["cross_printing_lag_reason"] = (
                "The accessible base printing is gaining momentum while this premium printing has not followed; this is a research lead, not a forecast."
                if eligible else
                "Cross-printing demand propagation criteria are not currently met."
            )
    return enriched


def classify_market_segment(signal: dict[str, Any]) -> str:
    """Classify an exact printing using cross-printing price relationships."""
    if signal.get("market_segment") in {"ordinary", "premium_collector"}:
        return str(signal["market_segment"])
    if bool(signal.get("is_serialized")) or bool(signal.get("is_premium_collectible")):
        return "premium_collector"
    return "ordinary"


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
    demand_status = result.get("demand_evidence_status") or ("available" if demand_score is not None else "unavailable")
    demand_score = max(0.0, min(100.0, demand_score)) if demand_score is not None else 0.0
    attention_score = max(0.0, min(100.0, _number(result.get("cultural_attention_score"), 0.0) or 0.0))
    attention_status = result.get("cultural_evidence_status") or "unavailable"

    recent_printings = _number(result.get("recent_printings_365d"))
    supply_fresh = bool(result.get("supply_data_fresh"))
    if supply_fresh and recent_printings is not None:
        supply_score = 75.0 if recent_printings <= 1 else 45.0 if recent_printings == 2 else 15.0
    else:
        supply_score = 35.0

    confidence = max(0.0, min(100.0, _number(result.get("confidence_pct"), 0.0) or 0.0))
    raw_score = 0.45 * momentum_score + 0.15 * demand_score + 0.10 * attention_score + 0.15 * supply_score + 0.15 * confidence
    price_quality = _number(result.get("price_data_quality_score"))
    if price_quality is None:
        price_quality = 90.0
        price_quality_status = "not_measured"
    else:
        price_quality = max(0.0, min(100.0, price_quality))
        price_quality_status = str(result.get("price_data_quality_status") or "measured")
    # Sparse or stale price history tempers a ranking; it is not a proxy for sales.
    price_quality_factor = 0.65 + 0.0035 * price_quality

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
    score = raw_score * liquidity_factor * price_quality_factor * (1.0 - 0.0035 * reprint_risk)
    anomalous = bool(result.get("price_spike_anomaly"))
    if anomalous:
        score *= 0.10

    early_attention = (
        segment == "ordinary"
        and ORDINARY_BREAKOUT_MIN_PRICE <= price <= ORDINARY_BREAKOUT_MAX_PRICE
        and sales_count is None
        and not anomalous
        and attention_status == "verified"
        and attention_score >= 55
        and supply_fresh
        and recent_printings is not None
        and recent_printings <= 1
        and reprint_risk <= 25
        and confidence >= 45
        and price_quality >= 65
        and momentum_score < 35
    )
    tier = "early_attention" if early_attention else "strong" if score >= 65 else "developing" if score >= 45 else "emerging" if score >= 25 else "low_evidence"
    eligible = (
        segment == "ordinary"
        and ORDINARY_BREAKOUT_MIN_PRICE <= price <= ORDINARY_BREAKOUT_MAX_PRICE
        and not anomalous
        and sales_count is not None
        and sales_count >= 3
        and score >= 25
    )
    if anomalous:
        reason = result.get("price_spike_anomaly_reason") or "A price-spike anomaly is flagged; excluded from breakout ranking pending confirmation."
    elif early_attention:
        reason = "Early attention acceleration is verified across multiple sources while price momentum is still developing; sales depth remains unverified."
    elif sales_count is not None and sales_count < 3:
        reason = "Fewer than three sales in the last 30 days; thin liquidity prevents promotion."
    elif sales_count is None:
        reason = "Momentum is promising, but 30-day sales depth is unverified; provisional ranking only."
    elif not supply_fresh:
        reason = "Price momentum is present, but supply data is not fresh enough to assess reprint pressure."
    else:
        reason = "Ranked on percentage momentum, acceleration, supply context, confidence, liquidity, and reprint risk."
        if demand_status == "unavailable":
            reason += " Verified sales-demand evidence is not connected yet, so it is not credited."
        elif demand_status == "limited":
            reason += " Sales-demand evidence is limited and receives a confidence discount."
        if price_quality_status == "limited":
            reason += " Price-history coverage is limited, so the ranking is discounted."
        elif price_quality_status == "not_measured":
            reason += " Price-history quality was not separately measured for this signal."
        if attention_status == "limited":
            reason += " Cultural attention evidence is limited."
        elif attention_status == "unavailable":
            reason += " No sourced cultural-attention evidence is currently available."

    result.update({
        "breakout_potential_score": round(score, 2),
        "breakout_tier": tier,
        "breakout_eligible": eligible,
        "breakout_early_attention": early_attention,
        "breakout_liquidity_status": liquidity_status,
        "breakout_reprint_risk_score": round(reprint_risk, 1),
        "breakout_momentum_score": round(momentum_score, 1),
        "breakout_demand_score": round(demand_score, 1),
        "breakout_demand_status": demand_status,
        "breakout_attention_score": round(attention_score, 1),
        "breakout_attention_status": attention_status,
        "breakout_supply_score": round(supply_score, 1),
        "breakout_price_quality_score": round(price_quality, 1),
        "breakout_price_quality_status": price_quality_status,
        "breakout_price_quality_factor": round(price_quality_factor, 3),
        "breakout_reason": reason,
        "breakout_score_note": "Heuristic ranking score only; not a percentage-return forecast or probability of profit.",
    })
    return result


def select_breakout_candidates(signals: list[dict[str, Any]], per_segment: int = MAX_BREAKOUT_CANDIDATES, cross_printing_signals: list[dict[str, Any]] | None = None) -> dict[str, list[dict[str, Any]]]:
    """Return card-level ordinary opportunities and printing-level premium collector lanes.

    Ordinary market opportunities are card-level: alternate printings of one
    Oracle card must not occupy multiple shortlist slots or split one card
    between verified and provisional lanes. Keep the strongest eligible
    printing for that card. Premium collector opportunities remain
    printing-level because finish and treatment materially change value.
    """
    limit = max(1, min(int(per_segment), MAX_BREAKOUT_CANDIDATES))
    signals = apply_cross_printing_relationships(cross_printing_signals if cross_printing_signals is not None else signals)
    buckets: dict[str, list[dict[str, Any]]] = {"ordinary": [], "premium": [], "provisional": [], "cross_printing_lagging": []}
    best_ordinary: dict[str, tuple[str, dict[str, Any]]] = {}
    best_premium: dict[str, dict[str, Any]] = {}

    def rank(item: dict[str, Any]) -> tuple[float, float, float]:
        return (
            float(item.get("breakout_potential_score") or 0),
            float(item.get("confidence_pct") or 0),
            float(item.get("price_data_quality_score") or 0),
        )

    for signal in signals:
        scored = score_breakout_potential(signal)
        if scored.get("status") != "forecast":
            continue
        segment = scored.get("market_segment")
        if segment not in {"ordinary", "premium_collector"}:
            continue
        if scored.get("cross_printing_lag_status") == "lagging_opportunity":
            buckets["cross_printing_lagging"].append(scored)

        if segment == "premium_collector":
            identity = str(scored.get("printing_variant_id") or scored.get("printing_id") or scored.get("name") or "")
            if not identity:
                continue
            current = best_premium.get(identity)
            if current is None or rank(scored) > rank(current):
                best_premium[identity] = scored
            continue

        if not scored.get("breakout_eligible"):
            if scored.get("breakout_liquidity_status") != "unverified" or (
                scored.get("breakout_potential_score", 0) < 25 and not scored.get("breakout_early_attention")
            ):
                continue
            lane = "provisional"
        else:
            lane = "ordinary"

        identity = str(scored.get("oracle_id") or scored.get("printing_variant_id") or scored.get("printing_id") or scored.get("name") or "")
        if not identity:
            continue
        current = best_ordinary.get(identity)
        if current is None or rank(scored) > rank(current[1]):
            best_ordinary[identity] = (lane, scored)

    for lane, item in best_ordinary.values():
        buckets[lane].append(item)
    buckets["premium"] = list(best_premium.values())

    for lane in buckets:
        if lane == "cross_printing_lagging":
            buckets[lane].sort(
                key=lambda item: (float(item.get("cross_printing_lag_score") or 0), float(item.get("cross_printing_price_multiple") or 0)),
                reverse=True,
            )
        else:
            buckets[lane].sort(
                key=lambda item: (float(item.get("breakout_potential_score") or 0), float(item.get("confidence_pct") or 0)),
                reverse=True,
            )
        buckets[lane] = buckets[lane][:limit]
    return buckets



def _parse_day(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def backtest_breakout_series(name: str, points: list[dict[str, Any]]) -> dict[str, Any]:
    """
    Walk forward over a printing's own history and measure 7/30/90-day returns
    after price-only breakout scores. Features are restricted to observations
    on or before each as-of date; future points are used only as outcomes.
    """
    grouped: dict[date, list[float]] = {}
    for point in points:
        day = _parse_day(point.get("date"))
        price = _number(point.get("price"))
        if day is not None and price is not None and price > 0:
            grouped.setdefault(day, []).append(price)
    clean = [{"date": day, "price": median(values)} for day, values in sorted(grouped.items())]
    if len(clean) < 31:
        return {
            "name": name,
            "status": "insufficient_data",
            "candidate_observations": 0,
            "horizons": {},
            "reason": "At least 31 distinct daily observations are required for a 30-day momentum anchor.",
        }

    horizon_tolerances = {7: 2, 30: 7, 90: 7}
    samples: dict[int, list[dict[str, Any]]] = {7: [], 30: [], 90: []}
    last_sample_date: dict[int, date | None] = {7: None, 30: None, 90: None}
    candidate_dates: set[date] = set()
    recent_samples: list[dict[str, Any]] = []

    for index, current in enumerate(clean):
        as_of = current["date"]
        current_price = current["price"]
        anchor_prices: dict[int, float | None] = {}
        for lookback, tolerance in ((7, 3), (30, 7)):
            target = as_of - timedelta(days=lookback)
            anchor = next(
                (item for item in reversed(clean[:index + 1]) if item["date"] <= target),
                None,
            )
            anchor_prices[lookback] = (
                anchor["price"]
                if anchor is not None and (target - anchor["date"]).days <= tolerance
                else None
            )
        if anchor_prices[7] is None or anchor_prices[30] is None:
            continue

        change7 = (current_price / anchor_prices[7] - 1.0) * 100.0
        change30 = (current_price / anchor_prices[30] - 1.0) * 100.0
        scored = score_breakout_potential({
            "status": "forecast",
            "name": name,
            "printing_id": name,
            "latest_price": current_price,
            "change_7d_pct": change7,
            "change_30d_pct": change30,
            "confidence_pct": 50,
            "supply_data_fresh": False,
            "sales_count_30d": None,
            **measure_price_data_quality(clean[:index + 1], as_of),
        })
        if scored.get("market_segment") != "ordinary" or scored.get("breakout_potential_score", 0) < 25:
            continue

        sample = {
            "as_of": as_of.isoformat(),
            "as_of_price": round(current_price, 4),
            "breakout_score": scored["breakout_potential_score"],
            "actual_changes": {},
        }
        for horizon, tolerance in horizon_tolerances.items():
            previous_sample = last_sample_date[horizon]
            # Prevent overlapping outcome windows from making repeated daily
            # signals look like independent opportunities for this printing.
            if previous_sample is not None and (as_of - previous_sample).days < horizon:
                continue
            target = as_of + timedelta(days=horizon)
            outcome = next(
                (item for item in clean[index + 1:] if target <= item["date"] <= target + timedelta(days=tolerance)),
                None,
            )
            if outcome is None:
                continue
            actual = (outcome["price"] / current_price - 1.0) * 100.0
            samples[horizon].append({
                "as_of": as_of.isoformat(),
                "score": scored["breakout_potential_score"],
                "actual_change_pct": actual,
                "actual_horizon_days": (outcome["date"] - as_of).days,
            })
            last_sample_date[horizon] = as_of
            candidate_dates.add(as_of)
            sample["actual_changes"][str(horizon)] = round(actual, 2)
        if sample["actual_changes"]:
            recent_samples.append(sample)

    candidate_observations = len(candidate_dates)

    horizon_results: dict[str, Any] = {}
    for horizon, values in samples.items():
        actuals = [item["actual_change_pct"] for item in values]
        horizon_results[str(horizon)] = {
            "evaluated": len(values),
            "mean_actual_change_pct": round(mean(actuals), 2) if actuals else None,
            "median_actual_change_pct": round(median(actuals), 2) if actuals else None,
            "positive_return_share_pct": round(sum(value > 0 for value in actuals) / len(actuals) * 100, 1) if actuals else None,
            "double_return_share_pct": round(sum(value >= 100 for value in actuals) / len(actuals) * 100, 1) if actuals else None,
            "triple_return_share_pct": round(sum(value >= 200 for value in actuals) / len(actuals) * 100, 1) if actuals else None,
            "five_x_return_share_pct": round(sum(value >= 400 for value in actuals) / len(actuals) * 100, 1) if actuals else None,
        }

    evaluated = sum(len(values) for values in samples.values())
    return {
        "name": name,
        "status": "evaluated" if evaluated else "awaiting_outcomes",
        "candidate_observations": candidate_observations,
        "horizons": horizon_results,
        "recent_samples": recent_samples[-10:],
        "method": "Walk-forward price-only breakout heuristic. Each score uses only price observations available on or before its as-of date. Returns are realized 7/30/90-day outcomes, not predictions. Sales depth, catalysts, cultural attention and historical supply are not included in this price-only baseline.",
    }



def summarize_breakout_backtests(results: list[dict[str, Any]], printings_considered: int) -> dict[str, Any]:
    """Pool printing-level walk-forward outcomes without persisting additional history."""
    horizon_results: dict[str, Any] = {}
    for horizon in ("7", "30", "90"):
        rows = [
            result.get("horizons", {}).get(horizon, {})
            for result in results
            if result.get("horizons", {}).get(horizon, {}).get("evaluated", 0) > 0
        ]
        total = sum(int(row.get("evaluated") or 0) for row in rows)

        def weighted_share(key: str) -> float | None:
            if not total:
                return None
            weighted = sum(
                float(row.get(key) or 0.0) * int(row.get("evaluated") or 0)
                for row in rows
            )
            return round(weighted / total, 1)

        weighted_mean = (
            sum(
                float(row.get("mean_actual_change_pct") or 0.0) * int(row.get("evaluated") or 0)
                for row in rows
            ) / total
            if total else None
        )
        horizon_results[horizon] = {
            "evaluated": total,
            "mean_actual_change_pct": round(weighted_mean, 2) if weighted_mean is not None else None,
            "positive_return_share_pct": weighted_share("positive_return_share_pct"),
            "double_return_share_pct": weighted_share("double_return_share_pct"),
            "triple_return_share_pct": weighted_share("triple_return_share_pct"),
            "five_x_return_share_pct": weighted_share("five_x_return_share_pct"),
        }

    printings_evaluated = sum(
        1 for result in results
        if any(result.get("horizons", {}).get(h, {}).get("evaluated", 0) for h in ("7", "30", "90"))
    )
    candidate_observations = sum(int(result.get("candidate_observations") or 0) for result in results)
    sample_count_90d = horizon_results["90"]["evaluated"]
    printings_with_90d_outcomes = sum(
        1 for result in results
        if result.get("horizons", {}).get("90", {}).get("evaluated", 0) > 0
    )
    # Require both a meaningful number of independent 90-day windows and
    # broad printing coverage before describing the baseline as evaluated.
    status = "evaluated" if sample_count_90d >= 30 and printings_with_90d_outcomes >= 15 else "building" if any(
        horizon_results[h]["evaluated"] for h in ("7", "30", "90")
    ) else "insufficient_data"
    return {
        "status": status,
        "printings_considered": printings_considered,
        "printings_evaluated": printings_evaluated,
        "printings_with_90d_outcomes": printings_with_90d_outcomes,
        "candidate_observations": candidate_observations,
        "horizons": horizon_results,
        "method": "Tracked market-cohort, printing-level walk-forward baseline. Each printing has a horizon-specific cooldown to avoid overlapping outcome windows. Scores use only prior prices; future prices are used only for realized 7/30/90-day outcomes. Evaluation status requires at least 30 non-overlapping 90-day outcomes across 15 printings. This baseline excludes transaction depth, cultural attention, catalysts and historical supply.",
    }


def score_cultural_evidence(evidence: list[dict[str, Any]], as_of: date | datetime | None = None) -> dict[str, Any]:
    """Score sourced cultural attention separately from verified purchase-demand evidence."""
    now = as_of.date() if isinstance(as_of, datetime) else as_of or date.today()
    cutoff_7 = now - timedelta(days=7)
    cutoff_30 = now - timedelta(days=30)
    recent_mentions = prior_mentions = recent_engagement = 0
    sources: set[str] = set()
    sentiments: list[tuple[float, float]] = []
    recent_count = 0
    total_confidence = 0.0
    confidence_count = 0

    for row in evidence:
        timestamp = _parse_day(row.get("published_at") or row.get("observed_at"))
        if timestamp is None or timestamp < cutoff_30 or timestamp > now:
            continue
        mention_count = max(0, int(_number(row.get("mention_count"), 1) or 0))
        engagement = max(0, int(_number(row.get("engagement_count"), 0) or 0))
        source = str(row.get("source") or "").strip().lower()
        if source:
            sources.add(source)
        confidence = max(0.0, min(1.0, _number(row.get("evidence_confidence"), 0.5) or 0.0))
        total_confidence += confidence
        confidence_count += 1
        sentiment = _number(row.get("sentiment"))
        if sentiment is not None:
            sentiments.append((max(-1.0, min(1.0, sentiment)), max(1, mention_count) * max(0.1, confidence)))
        if timestamp >= cutoff_7:
            recent_count += 1
            recent_mentions += mention_count
            recent_engagement += engagement
        else:
            prior_mentions += mention_count

    evidence_count = recent_count + sum(
        1 for row in evidence
        if (day := _parse_day(row.get("published_at") or row.get("observed_at"))) is not None
        and cutoff_30 <= day < cutoff_7
    )
    if evidence_count == 0:
        return {
            "cultural_attention_score": None,
            "cultural_evidence_status": "unavailable",
            "cultural_evidence_count_30d": 0,
            "cultural_source_count_30d": 0,
            "cultural_mentions_7d": 0,
            "cultural_engagement_7d": 0,
            "cultural_acceleration_pct": None,
            "cultural_sentiment": None,
        }

    prior_daily_rate = prior_mentions / 23.0
    recent_daily_rate = recent_mentions / 7.0
    acceleration_pct = (
        (recent_daily_rate / prior_daily_rate - 1.0) * 100.0
        if prior_daily_rate > 0 else None
    )
    volume_score = min(30.0, math.log1p(recent_mentions) * 8.0)
    engagement_score = min(25.0, math.log1p(recent_engagement) * 4.0)
    source_score = min(20.0, len(sources) * 6.0)
    if acceleration_pct is not None:
        acceleration_score = min(15.0, max(0.0, acceleration_pct) * 0.05)
    else:
        acceleration_score = min(8.0, recent_mentions * 2.0) if recent_mentions else 0.0
    weighted_sentiment = (
        sum(value * weight for value, weight in sentiments) / sum(weight for _, weight in sentiments)
        if sentiments else 0.0
    )
    sentiment_score = 5.0 + 5.0 * weighted_sentiment
    average_confidence = total_confidence / confidence_count if confidence_count else 0.5
    quality_score = 10.0 * average_confidence
    score = min(100.0, (volume_score + engagement_score + source_score + acceleration_score + sentiment_score + quality_score) * average_confidence)

    status = "verified" if evidence_count >= 2 and len(sources) >= 2 else "limited"
    return {
        "cultural_attention_score": round(score, 2),
        "cultural_evidence_status": status,
        "cultural_evidence_count_30d": evidence_count,
        "cultural_source_count_30d": len(sources),
        "cultural_mentions_7d": recent_mentions,
        "cultural_engagement_7d": recent_engagement,
        "cultural_acceleration_pct": round(acceleration_pct, 1) if acceleration_pct is not None else None,
        "cultural_sentiment": round(weighted_sentiment, 3) if sentiments else None,
    }
