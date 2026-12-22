import unittest
from decimal import Decimal

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.card_intelligence import _safe_mana_value, infer_mechanical_roles, upsert_scryfall_metadata
from app.card_intelligence_models import Base, CardCollectibleProfile, CardCulturalSignal, CardOracleProfile, CardOracleSnapshot, CardPrintingProfile
from app.models import TrackedPrinting


class CardIntelligenceTests(unittest.TestCase):
    def test_scryfall_mana_value_is_safe_for_widened_numeric_column(self):
        self.assertEqual(_safe_mana_value(100000.0), Decimal("100000.0"))
        self.assertIsNone(_safe_mana_value(float("inf")))
        self.assertIsNone(_safe_mana_value(1_000_000_000_000))

    def test_oracle_mana_value_supports_large_scryfall_values(self):
        from sqlalchemy import Numeric
        column_type = CardOracleProfile.__table__.c.mana_value.type
        self.assertIsInstance(column_type, Numeric)
        self.assertEqual(column_type.precision, 12)
        self.assertEqual(column_type.scale, 3)

    def test_roles_are_explainable_text_hints(self):
        roles = infer_mechanical_roles(
            "Artifact Creature — Construct",
            "{T}: Add {G}.\nWhen this enters, draw a card.\nDestroy target artifact.",
            ["Reach"],
        )
        self.assertIn("mana_ramp", roles)
        self.assertIn("card_draw", roles)
        self.assertIn("targeted_removal", roles)
        self.assertIn("artifact_card", roles)
        self.assertIn("creature_card", roles)

    def test_profile_and_exact_printing_upsert_idempotently(self):
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(engine)
        # Card printing rows intentionally reference the application's tracked-printing table.
        from app.database import Base as AppBase
        AppBase.metadata.create_all(engine)
        factory = sessionmaker(bind=engine)
        card = {
            "id": "print-123",
            "oracle_id": "oracle-123",
            "name": "Test Artifact",
            "mana_cost": "{2}",
            "cmc": 2,
            "type_line": "Artifact Creature — Construct",
            "oracle_text": "{T}: Add {G}. Draw a card.",
            "colors": [],
            "color_identity": ["G"],
            "keywords": ["Reach"],
            "legalities": {"modern": "legal", "commander": "legal"},
            "produced_mana": ["G"],
            "reserved": False,
            "edhrec_rank": 1234,
            "set": "tst",
            "set_name": "Test Set",
            "collector_number": "12",
            "rarity": "rare",
            "released_at": "2026-01-01",
            "finishes": ["nonfoil", "foil"],
            "reprint": False,
            "promo": False,
            "digital": False,
            "lang": "en",
            "artist": "Test Artist",
            "illustration_id": "illustration-123",
            "full_art": True,
            "promo_types": ["surgefoil"],
            "flavor_text": "A test line.",
        }
        with factory() as db:
            db.add(TrackedPrinting(scryfall_id="print-123", name="Test Artifact", active=True, scope="market"))
            db.add(TrackedPrinting(scryfall_id="print-456", name="Test Artifact", active=True, scope="market"))
            db.commit()
            self.assertTrue(upsert_scryfall_metadata(db, card))
            second_printing = {**card, "id": "print-456", "set": "alt", "collector_number": "99"}
            self.assertTrue(upsert_scryfall_metadata(db, second_printing))
            db.commit()
            self.assertTrue(upsert_scryfall_metadata(db, card))
            db.commit()
            self.assertEqual(db.scalar(select(func.count()).select_from(CardOracleProfile)), 1)
            self.assertEqual(db.scalar(select(func.count()).select_from(CardPrintingProfile)), 2)
            self.assertEqual(db.scalar(select(func.count()).select_from(CardCollectibleProfile)), 2)
            collectible = db.get(CardCollectibleProfile, "print-123")
            self.assertEqual(collectible.artist, "Test Artist")
            self.assertTrue(collectible.full_art)
            self.assertEqual(db.scalar(select(func.count()).select_from(CardOracleSnapshot)), 1)
            changed = {**card, "legalities": {"modern": "not_legal", "commander": "legal"}, "oracle_text": "Draw two cards."}
            upsert_scryfall_metadata(db, changed)
            db.commit()
            self.assertEqual(db.scalar(select(func.count()).select_from(CardOracleSnapshot)), 2)
            profile = db.get(CardOracleProfile, "oracle-123")
            self.assertEqual(profile.legalities["modern"], "not_legal")
            self.assertEqual(profile.edhrec_rank, 1234)
            self.assertIn("card_draw", profile.mechanical_roles)
        engine.dispose()


if __name__ == "__main__":
    unittest.main()
