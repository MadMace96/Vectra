import unittest
from datetime import date, timedelta

from app.prediction_engine import _holdout_metrics, adaptive_walk_forward_forecast, shift_empirical_interval


def _series(days: int = 300, drift: float = 0.0015) -> list[dict]:
    start = date(2025, 1, 1)
    price = 4.0
    rows = []
    for index in range(days):
        # Deterministic daily path with a small cyclical component.
        price *= 1.0 + drift + (0.002 if index % 17 < 8 else -0.001)
        rows.append({"date": (start + timedelta(days=index)).isoformat(), "price": price})
    return rows


class AdaptivePredictionEngineTests(unittest.TestCase):
    def test_holdout_metrics_count_false_positives_and_missed_moves(self):
        result = _holdout_metrics([5.0, -5.0, 0.0, 4.0], [4.0, 3.0, 0.0, -4.0])
        self.assertEqual(result["sample_count"], 4)
        self.assertEqual(result["directional_sample_count"], 3)
        self.assertAlmostEqual(result["directional_accuracy_pct"], 33.3, places=1)
        self.assertAlmostEqual(result["false_positive_rate_pct"], 66.7, places=1)
        self.assertAlmostEqual(result["missed_opportunity_rate_pct"], 66.7, places=1)
    def test_walk_forward_engine_trains_only_on_matured_history(self):
        rows = _series()
        result = adaptive_walk_forward_forecast(rows, date.fromisoformat(rows[-1]["date"]))
        self.assertEqual(result["engine_status"], "active")
        self.assertGreaterEqual(result["training_samples"], 12)
        self.assertFalse(result["probability_calibrated"])
        self.assertGreaterEqual(result["range_low_price"], 0)
        self.assertLessEqual(result["range_low_price"], result["range_high_price"])
        self.assertEqual(set(result["ensemble_weights"]), {"trend", "reversion", "flat"})
        self.assertAlmostEqual(sum(result["ensemble_weights"].values()), 1.0, places=2)
        self.assertGreaterEqual(result["interval_calibration_samples"], 5)
        holdout = result["holdout_evaluation"]
        self.assertEqual(holdout["adaptive_ensemble"]["sample_count"], result["interval_calibration_samples"])
        self.assertIn("false_positive_rate_pct", holdout["adaptive_ensemble"])
        self.assertIn("missed_opportunity_rate_pct", holdout["adaptive_ensemble"])
        self.assertIn("beats_flat_baseline", holdout["adaptive_ensemble"])
        self.assertIn("trend", holdout)
        self.assertIn("reversion", holdout)
        self.assertIn("flat", holdout)
        self.assertIn("untouched later chronological outcomes", result["holdout_evaluation_note"])

    def test_two_hundred_forty_day_history_can_supply_fit_and_holdout_samples(self):
        rows = _series(days=247)
        result = adaptive_walk_forward_forecast(rows, date.fromisoformat(rows[-1]["date"]))
        self.assertEqual(result["engine_status"], "active")
        self.assertGreaterEqual(result["weight_fit_samples"], 6)
        self.assertGreaterEqual(result["interval_calibration_samples"], 5)

    def test_engine_warms_up_without_enough_matured_outcomes(self):
        rows = _series(days=110)
        result = adaptive_walk_forward_forecast(rows, date.fromisoformat(rows[-1]["date"]))
        self.assertEqual(result["engine_status"], "warming_up")
        self.assertLess(result["training_samples"], 12)

    def test_future_prices_after_as_of_are_never_used(self):
        rows = _series(days=300)
        as_of = date.fromisoformat(rows[250]["date"])
        result = adaptive_walk_forward_forecast(rows, as_of)
        truncated = adaptive_walk_forward_forecast(rows[:251], as_of)
        self.assertEqual(result, truncated)

    def test_news_adjustment_shifts_both_empirical_range_bounds(self):
        forecast = {
            "engine_status": "active",
            "range_low_change_pct": -5.0,
            "range_high_change_pct": 12.0,
            "range_low_price": 9.5,
            "range_high_price": 11.2,
            "interval_method": "price-only interval",
        }
        result = shift_empirical_interval(forecast, 10.0, 2.5)
        self.assertEqual(result["range_low_change_pct"], -2.5)
        self.assertEqual(result["range_high_change_pct"], 14.5)
        self.assertEqual(result["range_low_price"], 9.75)
        self.assertEqual(result["range_high_price"], 11.45)
        self.assertEqual(result["news_adjustment_pct_points"], 2.5)
        self.assertIn("not a calibrated probability interval", result["interval_method"])

    def test_invalid_and_future_points_are_ignored(self):
        rows = _series()
        as_of = date.fromisoformat(rows[-1]["date"])
        rows.extend([
            {"date": (as_of + timedelta(days=1)).isoformat(), "price": 999999},
            {"date": as_of.isoformat(), "price": -1},
            {"date": "not-a-date", "price": 5},
        ])
        result = adaptive_walk_forward_forecast(rows, as_of)
        self.assertEqual(result["engine_status"], "active")
        self.assertLess(result["predicted_price"], 100)


if __name__ == "__main__":
    unittest.main()
