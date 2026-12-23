import unittest
from datetime import timezone

from app.youtube_signals import _published_at, is_relevant_video, select_youtube_market_candidates


class YouTubeSignalMatchingTests(unittest.TestCase):
    def test_requires_exact_card_name_and_mtg_context(self):
        self.assertTrue(is_relevant_video(
            "The One Ring",
            "The One Ring is still absurd in Modern - MTG",
            "Deck tech and card discussion.",
        ))
        self.assertFalse(is_relevant_video(
            "The One Ring",
            "A review of the movie prop The One Ring",
            "Fantasy collectibles.",
        ))
        self.assertFalse(is_relevant_video(
            "Ring",
            "Magic the Gathering deck tech",
            "A ring-shaped token is discussed.",
        ))

    def test_market_candidate_selector_balances_breakout_downside_and_premium_lanes(self):
        groups = {
            "breakout_provisional": [{"oracle_id": "early", "name": "Early Attention", "breakout_potential_score": 15, "breakout_attention_score": 80, "breakout_early_attention": True}] + [{"oracle_id": f"ordinary-{i}", "name": f"Ordinary {i}", "breakout_potential_score": 90-i} for i in range(8)],
            "downside": [{"oracle_id": f"down-{i}", "name": f"Down {i}"} for i in range(4)],
            "premium_collector": [{"oracle_id": f"premium-{i}", "name": f"Premium {i}"} for i in range(4)],
            "upside": [{"oracle_id": f"up-{i}", "name": f"Up {i}"} for i in range(4)],
        }
        selected = select_youtube_market_candidates({"opportunity_groups": groups}, limit=10)
        self.assertEqual(len(selected), 10)
        self.assertEqual(len({item["oracle_id"] for item in selected}), 10)
        self.assertGreaterEqual(sum(item["oracle_id"].startswith("ordinary-") or item["oracle_id"] == "early" for item in selected), 6)
        self.assertEqual(selected[0]["oracle_id"], "early")
        self.assertGreaterEqual(sum(item["oracle_id"].startswith("down-") for item in selected), 2)
        self.assertGreaterEqual(sum(item["oracle_id"].startswith("premium-") for item in selected), 2)

    def test_market_candidate_selector_deduplicates_multiple_printings_of_same_oracle(self):
        groups = {"breakout": [{"oracle_id": "oracle-1", "name": "Card A"}, {"oracle_id": "oracle-1", "name": "Card A alt art"}]}
        selected = select_youtube_market_candidates({"opportunity_groups": groups}, limit=10)
        self.assertEqual(len(selected), 1)

    def test_published_at_is_normalized_to_utc(self):
        parsed = _published_at("2026-12-20T12:30:00Z")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.tzinfo, timezone.utc)

    def test_invalid_published_at_is_ignored(self):
        self.assertIsNone(_published_at("not-a-date"))


if __name__ == "__main__":
    unittest.main()
