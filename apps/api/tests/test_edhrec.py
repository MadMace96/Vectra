import unittest

from app.edhrec import aggregate_commander_pages, commander_slug, parse_commander_adoption, parse_commander_index


class EdhrecParsingTests(unittest.TestCase):
    def test_commander_slug_normalizes_front_face_and_punctuation(self):
        self.assertEqual(commander_slug("Maralen, Fae Ascendant"), "maralen-fae-ascendant")
        self.assertEqual(commander_slug("Esika, God of the Tree // The Prismatic Bridge"), "esika-god-of-the-tree")

    def test_commander_index_supports_nested_and_root_cardviews(self):
        payload = {
            "cardviews": [
                {"name": "Commander A", "sanitized": "commander-a", "num_decks": 100},
                {"name": "Commander B", "sanitized": "commander-b", "num_decks": 200},
                {"name": "Commander B", "sanitized": "commander-b", "num_decks": 200},
            ]
        }
        rows = parse_commander_index(payload, 10)
        self.assertEqual([row["slug"] for row in rows], ["commander-b", "commander-a"])

    def test_commander_adoption_deduplicates_cards_across_categories(self):
        payload = {
            "container": {
                "json_dict": {
                    "card": {"num_decks": 500},
                    "cardlists": [
                        {"cardviews": [{"name": "Sol Ring", "num_decks": 450, "potential_decks": 500}]},
                        {"cardviews": [{"name": "Sol Ring", "num_decks": 450, "potential_decks": 500},
                                       {"name": "Arcane Signet", "num_decks": 300, "potential_decks": 500}]},
                    ],
                }
            }
        }
        total, cards = parse_commander_adoption(payload)
        self.assertEqual(total, 500)
        self.assertEqual(cards, {"Sol Ring": 450, "Arcane Signet": 300})

    def test_aggregate_uses_shared_sample_denominator_and_labels_partial_sample(self):
        page_a = {
            "container": {"json_dict": {
                "card": {"num_decks": 100},
                "cardlists": [{"cardviews": [{"name": "Sol Ring", "num_decks": 90}]}],
            }}
        }
        page_b = {
            "container": {"json_dict": {
                "card": {"num_decks": 200},
                "cardlists": [{"cardviews": [{"name": "Sol Ring", "num_decks": 180},
                                              {"name": "Signet", "num_decks": 80}]}],
            }}
        }
        result = aggregate_commander_pages([
            ("commander-a", "Commander A", page_a),
            ("commander-b", "Commander B", page_b),
        ])
        sol = result["sol ring"]
        self.assertEqual(sol["deck_count"], 270)
        self.assertEqual(sol["sampled_decks"], 300)
        self.assertEqual(sol["sampled_commander_count"], 2)
        self.assertEqual(result["signet"]["sampled_decks"], 300)


if __name__ == "__main__":
    unittest.main()
