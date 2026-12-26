import unittest
from datetime import date, timedelta

from app.format_adoption import backtest_adoption_lead, summarize_format_adoption


class FormatAdoptionTests(unittest.TestCase):
    def test_formats_are_scored_independently_and_cohort_matched(self):
        day = date(2026, 12, 23)
        rows = [
            {"format": "modern", "observed_at": day - timedelta(days=7), "deck_count": 10, "sampled_decks": 100, "sample_cohort_hash": "m", "source": "league"},
            {"format": "modern", "observed_at": day, "deck_count": 15, "sampled_decks": 100, "sample_cohort_hash": "m", "source": "league"},
            {"format": "standard", "observed_at": day - timedelta(days=7), "deck_count": 20, "sampled_decks": 100, "sample_cohort_hash": "old", "source": "league"},
            {"format": "standard", "observed_at": day, "deck_count": 30, "sampled_decks": 100, "sample_cohort_hash": "new", "source": "league"},
        ]
        result = summarize_format_adoption(rows, day)
        self.assertEqual(result["modern"]["change_7d_pct"], 50.0)
        self.assertIsNone(result["standard"]["change_7d_pct"])
        self.assertEqual(result["standard"]["status"], "baseline_only")

    def test_same_day_provider_rows_remain_separate_cohorts(self):
        day = date(2026, 12, 23)
        rows = [
            {"format": "modern", "observed_at": day - timedelta(days=7), "deck_count": 10, "sampled_decks": 100, "sample_cohort_hash": "a", "source": "source-a"},
            {"format": "modern", "observed_at": day, "deck_count": 20, "sampled_decks": 100, "sample_cohort_hash": "a", "source": "source-a"},
            {"format": "modern", "observed_at": day, "deck_count": 80, "sampled_decks": 100, "sample_cohort_hash": "b", "source": "source-b"},
        ]
        result = summarize_format_adoption(rows, day)
        self.assertEqual(result["modern"]["source"], "source-a")
        self.assertEqual(result["modern"]["sample_cohort_hash"], "a")
        self.assertEqual(result["modern"]["change_7d_pct"], 100.0)

    def test_backtest_uses_exact_printing_and_excludes_collector_segment(self):
        origin = date(2026, 1, 1)
        prices = {
            "ordinary-printing": [
                {"oracle_id": "o1", "market_segment": "ordinary", "observed_at": origin - timedelta(days=30), "price": 9},
                {"oracle_id": "o1", "market_segment": "ordinary", "observed_at": origin, "price": 10},
                {"oracle_id": "o1", "market_segment": "ordinary", "observed_at": origin + timedelta(days=30), "price": 12},
                {"oracle_id": "o1", "market_segment": "ordinary", "observed_at": origin + timedelta(days=60), "price": 15},
            ],
            "collector-printing": [
                {"oracle_id": "o1", "market_segment": "collector", "observed_at": origin, "price": 100},
                {"oracle_id": "o1", "market_segment": "collector", "observed_at": origin + timedelta(days=30), "price": 200},
            ],
        }
        signal = {"oracle_id": "o1", "format": "modern", "observed_at": origin, "inclusion_pct": 20, "previous_inclusion_pct": 10, "sample_cohort_hash": "same", "previous_sample_cohort_hash": "same"}
        result = backtest_adoption_lead([signal], prices, horizons=(30, 60))
        self.assertEqual(result["status"], "evaluated")
        self.assertEqual(result["collector_printings_excluded"], 1)
        self.assertEqual(result["outcomes"]["30d"]["sample_count"], 1)
        self.assertEqual(result["by_format"]["modern"]["30d"]["sample_count"], 1)
        self.assertAlmostEqual(result["outcomes"]["30d"]["mean_forward_return_pct"], 20.0)

    def test_backtest_can_detect_adoption_emerging_from_zero(self):
        origin = date(2026, 1, 1)
        signal = {"oracle_id": "o1", "format": "pioneer", "observed_at": origin,
                  "inclusion_pct": 1.0, "previous_inclusion_pct": 0.0,
                  "sample_cohort_hash": "same", "previous_sample_cohort_hash": "same"}
        prices = {"printing": [
            {"oracle_id": "o1", "market_segment": "ordinary", "observed_at": origin - timedelta(days=30), "price": 10},
            {"oracle_id": "o1", "market_segment": "ordinary", "observed_at": origin, "price": 10},
            {"oracle_id": "o1", "market_segment": "ordinary", "observed_at": origin + timedelta(days=30), "price": 11},
        ]}
        result = backtest_adoption_lead([signal], prices, horizons=(30,))
        self.assertEqual(result["status"], "evaluated")
        self.assertEqual(result["outcomes"]["30d"]["sample_count"], 1)

    def test_backtest_rejects_adoption_change_across_different_cohorts(self):
        origin = date(2026, 1, 1)
        signal = {"oracle_id": "o1", "format": "modern", "observed_at": origin,
                  "inclusion_pct": 20, "previous_inclusion_pct": 10,
                  "sample_cohort_hash": "current", "previous_sample_cohort_hash": "previous"}
        prices = {"printing": [
            {"oracle_id": "o1", "market_segment": "ordinary", "observed_at": origin, "price": 10},
            {"oracle_id": "o1", "market_segment": "ordinary", "observed_at": origin + timedelta(days=30), "price": 15},
        ]}
        result = backtest_adoption_lead([signal], prices, horizons=(30,))
        self.assertEqual(result["status"], "insufficient_data")
        self.assertEqual(result["adoption_trigger_count"], 0)

    def test_insufficient_data_is_not_reported_as_zero_lift(self):
        result = backtest_adoption_lead([], {}, horizons=(7, 30, 60))
        self.assertEqual(result["status"], "insufficient_data")
        self.assertIsNone(result["outcomes"]["30d"]["predictive_lift_pp"])


if __name__ == "__main__":
    unittest.main()
