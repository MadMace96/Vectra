import unittest
from datetime import timezone

from app.youtube_signals import _published_at, is_relevant_video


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

    def test_published_at_is_normalized_to_utc(self):
        parsed = _published_at("2026-12-20T12:30:00Z")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.tzinfo, timezone.utc)

    def test_invalid_published_at_is_ignored(self):
        self.assertIsNone(_published_at("not-a-date"))


if __name__ == "__main__":
    unittest.main()
