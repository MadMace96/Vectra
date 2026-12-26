"""Adaptive, walk-forward MTG price prediction.

This is a transparent ensemble, not a trained black-box model. Candidate models
are scored only on historical forecast origins whose 30-day outcomes were already
observable at the current as-of date. The resulting weights and residual interval
are stored with each live signal for auditability.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from math import isfinite
from statistics import median
from typing import Any

MODEL_VERSION = "adaptive-walk-forward-v1"
HORIZON_DAYS = 30
MIN_TRAINING_SAMPLES = 12
MAX_ABS_RETURN_PCT = 35.0


def _day(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _clean_points(points: list[dict[str, Any]], as_of: date) -> list[dict[str, Any]]:
    by_day: dict[date, float] = {}
    for point in points:
        day = _day(point.get("date"))
        try:
            price = float(point.get("price"))
        except (TypeError, ValueError, OverflowError):
            continue
        if day is None or day > as_of or not isfinite(price) or price <= 0:
            continue
        by_day[day] = price
    return [{"date": day, "price": by_day[day]} for day in sorted(by_day)]


def _nearest(points: list[dict[str, Any]], target: date, tolerance: int = 7) -> float | None:
    candidates = [
        point for point in points
        if abs((point["date"] - target).days) <= tolerance
    ]
    if not candidates:
        return None
    return min(candidates, key=lambda point: abs((point["date"] - target).days))["price"]


def _pct(start: float | None, end: float) -> float | None:
    if start is None or start <= 0:
        return None
    value = (end / start - 1.0) * 100.0
    return value if isfinite(value) else None


def _candidate_returns(history: list[dict[str, Any]]) -> dict[str, float] | None:
    if len(history) < 30:
        return None
    latest = history[-1]
    current = latest["price"]
    day = latest["date"]
    p7 = _nearest(history, day - timedelta(days=7), 3)
    p30 = _nearest(history, day - timedelta(days=30), 7)
    p90 = _nearest(history, day - timedelta(days=90), 10)
    m7 = _pct(p7, current)
    m30 = _pct(p30, current)
    m90 = _pct(p90, current)
    # No annualized extrapolation: the trend forecast is intentionally shrunk.
    trend = max(-MAX_ABS_RETURN_PCT, min(MAX_ABS_RETURN_PCT,
        0.45 * (m7 or 0.0) + 0.35 * (m30 or 0.0) + 0.20 * (m90 or 0.0)))
    # A partial reversion toward the recent price median is a separate model.
    recent = [point["price"] for point in history if point["date"] >= day - timedelta(days=89)]
    median_price = median(recent) if len(recent) >= 10 else current
    reversion = max(-15.0, min(15.0, ((median_price / current) - 1.0) * 20.0))
    return {"trend": trend, "reversion": reversion, "flat": 0.0}


def _quantile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(len(ordered) - 1, lower + 1)
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _holdout_metrics(predictions: list[float], actuals: list[float], threshold: float = 2.0) -> dict[str, Any]:
    """Score directional usefulness on untouched chronological holdout outcomes."""
    if not predictions or len(predictions) != len(actuals):
        return {"sample_count": 0, "mae_pct": None}
    errors = [abs(predicted - actual) for predicted, actual in zip(predictions, actuals)]
    def direction(value: float) -> int:
        return 1 if value > threshold else -1 if value < -threshold else 0
    pairs = [(direction(predicted), direction(actual)) for predicted, actual in zip(predictions, actuals)]
    actionable = [(predicted, actual) for predicted, actual in pairs if predicted != 0]
    directional = [(predicted, actual) for predicted, actual in pairs if actual != 0]
    false_positives = sum(1 for predicted, actual in actionable if predicted != actual)
    missed = sum(1 for predicted, actual in directional if predicted != actual)
    correct_direction = sum(1 for predicted, actual in directional if predicted == actual)
    return {
        "sample_count": len(predictions),
        "mae_pct": round(sum(errors) / len(errors), 2),
        "directional_sample_count": len(directional),
        "directional_accuracy_pct": round(100.0 * correct_direction / len(directional), 1) if directional else None,
        "actionable_prediction_count": len(actionable),
        "false_positive_rate_pct": round(100.0 * false_positives / len(actionable), 1) if actionable else None,
        "missed_opportunity_rate_pct": round(100.0 * missed / len(directional), 1) if directional else None,
        "direction_threshold_pct": threshold,
    }

def adaptive_walk_forward_forecast(
    points: list[dict[str, Any]],
    as_of: date,
    horizon_days: int = HORIZON_DAYS,
) -> dict[str, Any]:
    """Return a 30-day ensemble estimate, or a transparent warm-up status."""
    if horizon_days < 1:
        raise ValueError("horizon_days must be positive")
    clean = _clean_points(points, as_of)
    if not clean:
        return {"engine_status": "insufficient_history", "model_version": MODEL_VERSION}

    # Historical origins are spaced weekly to reduce highly overlapping labels.
    samples: list[dict[str, Any]] = []
    for index in range(89, len(clean) - 1, 7):
        origin = clean[index]
        target = origin["date"] + timedelta(days=horizon_days)
        future = next(
            (point for point in clean[index + 1:]
             if target <= point["date"] <= target + timedelta(days=7)),
            None,
        )
        if future is None:
            continue
        candidates = _candidate_returns(clean[:index + 1])
        if not candidates:
            continue
        actual = _pct(origin["price"], future["price"])
        if actual is None:
            continue
        samples.append({"predictions": candidates, "actual": actual})

    if len(samples) < MIN_TRAINING_SAMPLES:
        return {
            "engine_status": "warming_up",
            "model_version": MODEL_VERSION,
            "training_samples": len(samples),
            "minimum_training_samples": MIN_TRAINING_SAMPLES,
            "reason": "The adaptive model needs at least twelve matured, time-separated 30-day outcomes for this printing.",
        }

    # Fit ensemble weights on the older portion, then estimate the interval
    # from a later chronological holdout. Do not reuse fit residuals as if they
    # were out-of-sample uncertainty.
    split = max(6, int(len(samples) * 0.67))
    fit_samples = samples[:split]
    calibration_samples = samples[split:]
    if len(calibration_samples) < 5:
        return {
            "engine_status": "warming_up",
            "model_version": MODEL_VERSION,
            "training_samples": len(samples),
            "minimum_training_samples": MIN_TRAINING_SAMPLES,
            "reason": "Not enough later holdout outcomes remain to estimate a useful residual range and evaluate directional errors.",
        }

    errors: dict[str, float] = {}
    for model in ("trend", "reversion", "flat"):
        errors[model] = sum(
            abs(sample["predictions"][model] - sample["actual"])
            for sample in fit_samples
        ) / len(fit_samples)

    inverse = {model: 1.0 / max(1.0, error) for model, error in errors.items()}
    total = sum(inverse.values())
    weights = {model: value / total for model, value in inverse.items()}

    current_candidates = _candidate_returns(clean)
    if current_candidates is None:
        return {
            "engine_status": "insufficient_history",
            "model_version": MODEL_VERSION,
            "training_samples": len(samples),
        }
    predicted = sum(weights[model] * current_candidates[model] for model in weights)
    predicted = max(-MAX_ABS_RETURN_PCT, min(MAX_ABS_RETURN_PCT, predicted))
    holdout_predictions = {
        model: [sample["predictions"][model] for sample in calibration_samples]
        for model in ("trend", "reversion", "flat")
    }
    ensemble_predictions = [
        sum(weights[model] * sample["predictions"][model] for model in weights)
        for sample in calibration_samples
    ]
    actuals = [sample["actual"] for sample in calibration_samples]
    holdout_metrics = {
        model: _holdout_metrics(values, actuals)
        for model, values in holdout_predictions.items()
    }
    holdout_metrics["adaptive_ensemble"] = _holdout_metrics(ensemble_predictions, actuals)
    flat_mae = holdout_metrics["flat"]["mae_pct"]
    ensemble_mae = holdout_metrics["adaptive_ensemble"]["mae_pct"]
    holdout_metrics["adaptive_ensemble"]["beats_flat_baseline"] = ensemble_mae < flat_mae if flat_mae is not None and ensemble_mae is not None else None
    trend_mae = holdout_metrics["trend"]["mae_pct"]
    holdout_metrics["adaptive_ensemble"]["beats_trend_baseline"] = ensemble_mae < trend_mae if trend_mae is not None and ensemble_mae is not None else None
    residuals = [actual - predicted for actual, predicted in zip(actuals, ensemble_predictions)]
    low_residual = _quantile(residuals, 0.20)
    high_residual = _quantile(residuals, 0.80)
    low = max(-MAX_ABS_RETURN_PCT, predicted + low_residual)
    high = min(MAX_ABS_RETURN_PCT, predicted + high_residual)
    if low > high:
        low, high = high, low

    return {
        "engine_status": "active",
        "model_version": MODEL_VERSION,
        "horizon_days": horizon_days,
        "predicted_change_pct": round(predicted, 2),
        "predicted_price": round(clean[-1]["price"] * (1.0 + predicted / 100.0), 2),
        "range_low_change_pct": round(low, 2),
        "range_high_change_pct": round(high, 2),
        "range_low_price": round(clean[-1]["price"] * (1.0 + low / 100.0), 2),
        "range_high_price": round(clean[-1]["price"] * (1.0 + high / 100.0), 2),
        "training_samples": len(samples),
        "weight_fit_samples": len(fit_samples),
        "interval_calibration_samples": len(calibration_samples),
        "holdout_evaluation": holdout_metrics,
        "holdout_evaluation_note": "Later chronological holdout outcomes, excluded from weight fitting and also used to estimate residual ranges; directional moves use a +/-2% deadband. Small samples are descriptive, not proof of predictive edge.",
        "model_mae_pct": {key: round(value, 2) for key, value in errors.items()},
        "ensemble_weights": {key: round(value, 3) for key, value in weights.items()},
        "interval_method": "empirical 20th–80th percentile of walk-forward ensemble residuals; not a calibrated probability interval",
        "probability_calibrated": False,
        "validation_method": "weekly rolling origins; each feature uses only prices available at that origin; only matured 30-day outcomes are scored",
    }



def shift_empirical_interval(
    forecast: dict[str, Any],
    latest_price: float,
    adjustment_pct_points: float,
) -> dict[str, Any]:
    """Shift a price-only residual interval by the separately applied catalyst adjustment."""
    result = dict(forecast)
    if result.get("engine_status") != "active":
        return result
    try:
        price = float(latest_price)
        adjustment = float(adjustment_pct_points)
        low = float(result["range_low_change_pct"]) + adjustment
        high = float(result["range_high_change_pct"]) + adjustment
    except (KeyError, TypeError, ValueError, OverflowError):
        return result
    if not all(isfinite(value) for value in (price, adjustment, low, high)) or price <= 0:
        return result
    low = max(-MAX_ABS_RETURN_PCT, min(MAX_ABS_RETURN_PCT, low))
    high = max(-MAX_ABS_RETURN_PCT, min(MAX_ABS_RETURN_PCT, high))
    if low > high:
        low, high = high, low
    result.update({
        "range_low_change_pct": round(low, 2),
        "range_high_change_pct": round(high, 2),
        "range_low_price": round(price * (1.0 + low / 100.0), 2),
        "range_high_price": round(price * (1.0 + high / 100.0), 2),
        "news_adjustment_pct_points": round(adjustment, 2),
        "interval_method": "empirical 20th–80th percentile of later walk-forward residuals, shifted by the separately applied bounded news adjustment; not a calibrated probability interval",
    })
    return result
