import time
import unittest

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.competitive import SPICERACK_FORMATS, competitive_card_adoption, competitive_card_partners, import_topdeck_event, parse_deck_cards, _event_payload
from app.competitive_models import Base, CompetitiveDeck, CompetitiveDeckCard, CompetitiveEvent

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
            "format": "Modern", "startDate": time.time() - 86400,
            "standings": [{"id": "player-private", "name": "Private Player", "decklist": "4 Lightning Bolt"}],
        })
        self.assertEqual(event["provider_event_id"], "event-1")
        self.assertEqual(event["format"], "Modern")
        self.assertEqual(len(standings), 1)
        self.assertNotIn("Private Player", repr(event))

    def test_future_event_is_rejected_to_protect_historical_evaluation(self):
        with self.assertRaisesRegex(ValueError, "future"):
            _event_payload({
                "TID": "future-event", "format": "Modern",
                "startDate": time.time() + 3600, "standings": [],
            })

    def test_reimport_is_idempotent_and_player_identity_is_not_stored(self):
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine)
        payload = {
            "TID": "stable-event",
            "tournamentName": "Modern Challenge",
            "game": "Magic: The Gathering",
            "format": "Modern",
            "startDate": time.time() - 86400,
            "topCut": 8,
            "standings": [
                {"id": "opaque-player-1", "name": "Private Name One", "standing": 1, "decklist": "4 Lightning Bolt\n4 Island\nSideboard\n2 Negate"},
                {"id": "opaque-player-2", "name": "Private Name Two", "standing": 2, "decklist": "4 Lightning Bolt\n4 Island"},
            ],
        }
        with factory() as db:
            first = import_topdeck_event(db, payload)
            second = import_topdeck_event(db, payload)
            self.assertEqual(first["decks"], 2)
            self.assertEqual(second["decks"], 2)
            self.assertEqual(db.scalar(select(func.count()).select_from(CompetitiveEvent)), 1)
            self.assertEqual(db.scalar(select(func.count()).select_from(CompetitiveDeck)), 2)
            self.assertEqual(db.scalar(select(func.count()).select_from(CompetitiveDeckCard)), 5)
            adoption = competitive_card_adoption(format="Modern", days=30, limit=100, db=db)
            lightning = next(card for card in adoption["cards"] if card["name"] == "Lightning Bolt")
            self.assertEqual(lightning["decks"], 2)
            self.assertEqual(lightning["adoption_pct"], 100.0)
            self.assertEqual(lightning["top_cut_share_pct"], 100.0)
            self.assertNotIn("Negate", {card["name"] for card in adoption["cards"]})
            event = db.scalar(select(CompetitiveEvent))
            self.assertNotIn("Private Name", repr(event.__dict__))
            self.assertNotIn("opaque-player", repr(db.scalars(select(CompetitiveDeck)).all()))
        engine.dispose()


    def test_partner_lift_measures_real_decklist_cooccurrence(self):
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine)
        payload = {
            "TID": "synergy-event",
            "tournamentName": "Modern Challenge",
            "game": "Magic: The Gathering",
            "format": "Modern",
            "startDate": time.time() - 86400,
            "topCut": 8,
            "standings": [
                {"id": "player-a", "standing": 1, "decklist": "4 Lightning Bolt\n4 Monastery Swiftspear"},
                {"id": "player-b", "standing": 2, "decklist": "4 Lightning Bolt\n4 Monastery Swiftspear"},
                {"id": "player-c", "standing": 3, "decklist": "4 Opt"},
            ],
        }
        with factory() as db:
            import_topdeck_event(db, payload)
            result = competitive_card_partners(
                card_name="Lightning Bolt",
                format="Modern",
                days=30,
                limit=20,
                min_pair_decks=2,
                db=db,
            )
            partner = next(row for row in result["partners"] if row["name"] == "Monastery Swiftspear")
            self.assertEqual(result["decks_with_card"], 2)
            self.assertEqual(result["decks_with_decklists"], 3)
            self.assertEqual(partner["shared_decks"], 2)
            self.assertEqual(partner["support_pct"], 66.67)
            self.assertEqual(partner["confidence_pct"], 100.0)
            self.assertEqual(partner["lift"], 1.5)
            self.assertEqual(partner["top_cut_share_pct"], 100.0)
        engine.dispose()


    def test_spicerack_uses_documented_title_case_format_filters(self):
        self.assertEqual(SPICERACK_FORMATS, ("Standard", "Pioneer", "Modern", "Legacy", "Pauper"))

    def test_spicerack_decklist_text_imports_with_distinct_provider_identity(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine)
        payload = {
            "TID": "spicerack-event-1", "tournamentName": "Pioneer RCQ",
            "format": "Pioneer", "startDate": time.time() - 86400,
            "players": 32, "topCut": 8,
            "standings": [
                {"standing": 1, "wins": 5, "losses": 1, "draws": 0,
                 "decklist_text": "4 Fatal Push\n4 Thoughtseize\nSideboard\n2 Duress"}
            ],
        }
        with factory() as db:
            result = import_topdeck_event(db, payload, provider="spicerack")
            self.assertEqual(result["decks"], 1)
            event = db.scalar(select(CompetitiveEvent))
            self.assertEqual(event.provider, "spicerack")
            self.assertEqual(event.format, "Pioneer")
            cards = db.scalars(select(CompetitiveDeckCard)).all()
            self.assertEqual({row.card_name for row in cards}, {"Fatal Push", "Thoughtseize", "Duress"})
            self.assertEqual(next(row.board for row in cards if row.card_name == "Duress"), "sideboard")
        engine.dispose()



if __name__ == "__main__":
    unittest.main()
