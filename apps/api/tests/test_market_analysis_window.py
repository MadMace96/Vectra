import unittest
from datetime import date, timedelta

from app.market import MARKET_ANALYSIS_WINDOW_SIZE, MARKET_UNIVERSE_PAGES_PER_QUERY, market_analysis_window, summarize_analysis_window


class MarketAnalysisWindowTests(unittest.TestCase):
    def test_daily_window_is_bounded_at_expanded_size(self):
        # The scheduler uses (ordinal - 1) modulo window count; anchor tests at window zero.
        first_day = date(2026, 12, 24) - timedelta(days=(date(2026, 12, 24).toordinal() - 1) % 3)
        result = market_analysis_window(12000, first_day, page_size=MARKET_ANALYSIS_WINDOW_SIZE)
        self.assertEqual(MARKET_ANALYSIS_WINDOW_SIZE, 5000)
        self.assertEqual(result["window_size"], 5000)
        self.assertEqual(result["window_count"], 3)
        self.assertEqual(result["window_printings"], 5000)

    def test_market_discovery_uses_five_pages_for_standard_search_lanes(self):
        self.assertEqual(MARKET_UNIVERSE_PAGES_PER_QUERY, 5)

    def test_rotation_advances_without_overlapping_offsets(self):
        first_day = date(2026, 12, 24) - timedelta(days=(date(2026, 12, 24).toordinal() - 1) % 3)
        windows = [
            market_analysis_window(12000, first_day + timedelta(days=offset), page_size=MARKET_ANALYSIS_WINDOW_SIZE)
            for offset in range(2)
        ]
        self.assertEqual(windows[1]["window_index"], (windows[0]["window_index"] + 1) % 3)
        self.assertEqual(windows[0]["window_size"], 5000)
        self.assertEqual(windows[1]["window_size"], 5000)

    def test_rotation_wraps_after_every_window_has_a_turn(self):
        total = 12000
        first_day = date(2026, 12, 24) - timedelta(days=(date(2026, 12, 24).toordinal() - 1) % 3)
        windows = [
            market_analysis_window(total, first_day + timedelta(days=offset), page_size=MARKET_ANALYSIS_WINDOW_SIZE)
            for offset in range(3)
        ]
        self.assertEqual(sorted(item["offset"] for item in windows), [0, 5000, 10000])
        self.assertEqual(sorted(item["window_printings"] for item in windows), [2000, 5000, 5000])
        wrapped = market_analysis_window(total, first_day + timedelta(days=3), page_size=MARKET_ANALYSIS_WINDOW_SIZE)
        self.assertEqual(wrapped["offset"], windows[0]["offset"])

    def test_coverage_summary_exposes_universe_and_full_rotation_estimate(self):
        first_day = date(2026, 12, 24) - timedelta(days=(date(2026, 12, 24).toordinal() - 1) % 3)
        result = summarize_analysis_window(12000, first_day)
        self.assertEqual(result["eligible_market_printings"], 12000)
        self.assertEqual(result["daily_analysis_target"], 5000)
        self.assertEqual(result["windows_per_full_rotation"], 3)
        self.assertEqual(result["estimated_full_rotation_days"], 3)
        self.assertEqual(result["current_window_offset"], 0)
        self.assertEqual(result["printings_in_current_window"], 5000)
        self.assertEqual(result["discovery_pages_per_standard_lane"], 5)

    def test_empty_market_universe_returns_a_safe_empty_window(self):
        result = market_analysis_window(0, date(2026, 12, 24))
        self.assertEqual(result["window_count"], 1)
        self.assertEqual(result["offset"], 0)
        self.assertEqual(result["window_printings"], 0)


if __name__ == "__main__":
    unittest.main()
