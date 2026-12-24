from datetime import date, timedelta

from app.prediction_engine import adaptive_walk_forward_forecast


def _series(days: int = 300, drift: float = 0.0015) -> list[dict]:
    start = date(2025, 1, 1)
    price = 4.0
    rows = []
    for index in range(days):
        # Deterministic daily path with a small cyclical component.
        price *= 1.0 + drift + (0.002 if index % 17 < 8 else -0.001)
        rows.append({"date": (start + timedelta(days=index)).isoformat(), "price": price})
    return rows


def test_walk_forward_engine_trains_only_on_matured_history():
    rows = _series()
    result = adaptive_walk_forward_forecast(rows, date.fromisoformat(rows[-1]["date"]))
    assert result["engine_status"] == "active"
    assert result["training_samples"] >= 12
    assert result["probability_calibrated"] is False
    assert 0 <= result["range_low_price"] <= result["range_high_price"]
    assert set(result["ensemble_weights"]) == {"trend", "reversion", "flat"}
    assert abs(sum(result["ensemble_weights"].values()) - 1.0) < 0.01


def test_engine_warms_up_without_enough_matured_outcomes():
    rows = _series(days=110)
    result = adaptive_walk_forward_forecast(rows, date.fromisoformat(rows[-1]["date"]))
    assert result["engine_status"] == "warming_up"
    assert result["training_samples"] < 12


def test_future_prices_after_as_of_are_never_used():
    rows = _series(days=300)
    as_of = date.fromisoformat(rows[250]["date"])
    result = adaptive_walk_forward_forecast(rows, as_of)
    truncated = adaptive_walk_forward_forecast(rows[:251], as_of)
    assert result == truncated


def test_invalid_and_future_points_are_ignored():
    rows = _series()
    as_of = date.fromisoformat(rows[-1]["date"])
    rows.extend([
        {"date": (as_of + timedelta(days=1)).isoformat(), "price": 999999},
        {"date": as_of.isoformat(), "price": -1},
        {"date": "not-a-date", "price": 5},
    ])
    result = adaptive_walk_forward_forecast(rows, as_of)
    assert result["engine_status"] == "active"
    assert result["predicted_price"] < 100
