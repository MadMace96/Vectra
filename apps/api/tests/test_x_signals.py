import unittest
from datetime import timezone

from app.x_signals import _engagement, _published_at, is_relevant_post


class XSignalMatchingTests(unittest.TestCase):
    def test_requires_exact_card_name_and_mtg_context(self):
        self.assertTrue(is_relevant_post("The One Ring", "The One Ring is still absurd in Modern - MTG"))
        self.assertFalse(is_relevant_post("The One Ring", "The movie prop The One Ring is amazing"))
        self.assertFalse(is_relevant_post("Ring", "MTG Commander deck tech about a ring-shaped token"))

    def test_published_at_is_normalized_to_utc(self):
        parsed = _published_at("2026-12-20T12:30:00Z")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.tzinfo, timezone.utc)

    def test_invalid_timestamp_is_ignored(self):
        self.assertIsNone(_published_at("not-a-date"))

    def test_engagement_sums_public_interactions(self):
        self.assertEqual(_engagement({"like_count": 10, "reply_count": 2, "retweet_count": 3, "quote_count": 1}), 16)


if __name__ == "__main__":
    unittest.main()
