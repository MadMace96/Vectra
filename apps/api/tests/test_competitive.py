import unittest

from app.competitive import parse_deck_cards, _event_payload


class CompetitiveParsingTests(unittest.TestCase):
    def test_structured_deck_object_preserves_board_and_quantity(self):
        cards = parse_deck_cards({
            "Mainboard": {"Lightning Bolt": {"count": 4}, "Island": {"count": 18}},
            "Sideboard": {"Negate": {"count": 2}},
            "Commander": {"Krenko, Mob Boss": {"count": 1}},
        })
        self.assertEqual(len(cards), 4)
        self.assertEqual(next(c["quantity"] for c in cards if c["card_name"] == "Lightning Bolt"), 4)
        self.assertEqual(next(c["board"] for c in cards if c["card_name"] == "Negate"), "sideboard")
        self.assertEqual(next(c["board"] for c in cards if c["card_name"] == "Krenko, Mob Boss"), "commander")

    def test_plaintext_decklist_parses_sideboard_and_x_suffix(self):
        cards = parse_deck_cards(decklist="4 Lightning Bolt\n2x Opt\nSideboard\n3 Negate")
        self.assertEqual({(c["card_name"], c["quantity"], c["board"]) for c in cards}, {
            ("Lightning Bolt", 4, "mainboard"), ("Opt", 2, "mainboard"), ("Negate", 3, "sideboard")
        })

    def test_event_parser_uses_provider_event_time_and_never_requires_player_names(self):
        event, standings = _event_payload({
            "TID": "event-1", "tournamentName": "Modern Challenge", "game": "Magic: The Gathering",
            "format": "Modern", "startDate": 1797800000,
            "standings": [{"id": "player-private", "name": "Private Player", "decklist": "4 Lightning Bolt"}],
        })
        self.assertEqual(event["provider_event_id"], "event-1")
        self.assertEqual(event["format"], "Modern")
        self.assertEqual(len(standings), 1)
        self.assertNotIn("name", event)


if __name__ == "__main__":
    unittest.main()
