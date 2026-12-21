import unittest
from datetime import date, timedelta

from app.signals import evaluate_price_series


class PriceSignalTests(unittest.TestCase):
    def test_insufficient_history_never_invents_forecast(self):
        today = date(2026, 12, 21)
        points = [{"date": today - timedelta(days=i), "price": 10.0} for i in range(4)][::-1]
        result = evaluate_price_series("Example", points, today)
        self.assertEqual(result["status"], "insufficient_data")
        self.assertNotIn("projected_price", result)

    def test_positive_momentum_produces_upside_watch(self):
        today = date(2026, 12, 21)
        points = [{"date": today - timedelta(days=13-i), "price": 10 + i * 0.4} for i in range(14)]
        result = evaluate_price_series("Rising Card", points, today)
        self.assertEqual(result["status"], "forecast")
        self.assertEqual(result["signal"], "upside_watch")
        self.assertGreater(result["projected_price"], result["latest_price"])

    def test_negative_momentum_produces_downside_watch(self):
        today = date(2026, 12, 21)
        points = [{"date": today - timedelta(days=13-i), "price": 20 - i * 0.6} for i in range(14)]
        result = evaluate_price_series("Falling Card", points, today)
        self.assertEqual(result["signal"], "downside_watch")
        self.assertLess(result["projected_price"], result["latest_price"])

    def test_flat_series_is_neutral(self):
        today = date(2026, 12, 21)
        points = [{"date": today - timedelta(days=13-i), "price": 10.0} for i in range(14)]
        result = evaluate_price_series("Flat Card", points, today)
        self.assertEqual(result["signal"], "neutral")
        self.assertEqual(result["projected_price"], 10.0)


if __name__ == "__main__":
    unittest.main()
