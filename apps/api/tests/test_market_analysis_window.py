import unittest
from datetime import date, timedelta

from app.market import MARKET_ANALYSIS_WINDOW_SIZE, MARKET_UNIVERSE_PAGES_PER_QUERY, market_analysis_window


class MarketAnalysisWindowTests(unittest.TestCase):
    def test_daily_window_is_bounded_at_expanded_size(self):
        result = market_analysis_window(12000, date(2026, 12, 24))
        self.assertEqual(MARKET_ANALYSIS_WINDOW_SIZE, 2500)
        self.assertEqual(result["window_size"], 2500)
        self.assertEqual(result["window_count"], 5)
        self.assertEqual(result["window_printings"], 2500)

    def test_market_discovery_uses_five_pages_for_standard_search_lanes(self):
        self.assertEqual(MARKET_UNIVERSE_PAGES_PER_QUERY, 5)

    def test_rotation_advances_without_overlapping_offsets(self):
        first = market_analysis_window(6000, date(2026, 12, 24))
        second = market_analysis_window(6000, date(2026, 12, 25))
        self.assertEqual(first["offset"], 0)
        self.assertEqual(second["offset"], 2500)
        self.assertNotEqual(first["window_index"], second["window_index"])

    def test_rotation_wraps_after_every_window_has_a_turn(self):
        total = 6000
        first_day = date(2026, 12, 24)
        windows = [
            market_analysis_window(total, first_day + timedelta(days=offset))
            for offset in range(3)
        ]
        self.assertEqual([item["offset"] for item in windows], [0, 2500, 5000])
        self.assertEqual([item["window_printings"] for item in windows], [2500, 2500, 1000])
        wrapped = market_analysis_window(total, first_day + timedelta(days=3))
        self.assertEqual(wrapped["offset"], 0)

    def test_empty_market_universe_returns_a_safe_empty_window(self):
        result = market_analysis_window(0, date(2026, 12, 24))
        self.assertEqual(result["window_count"], 1)
        self.assertEqual(result["offset"], 0)
        self.assertEqual(result["window_printings"], 0)


if __name__ == "__main__":
    unittest.main()
