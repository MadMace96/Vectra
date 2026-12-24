import unittest
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database import Base
from app.market import load_price_history_by_printing
from app.models import ExternalPriceObservation, PriceObservation, TrackedPrinting


class CardbaseSignalHistoryTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.printing_id = "00000000-0000-0000-0000-000000000001"
        self.db.add(TrackedPrinting(
            scryfall_id=self.printing_id,
            name="Test Card",
            active=True,
            scope="user",
        ))
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def add_external(self, observed_on, vendor, finish, price_type, currency, value):
        self.db.add(ExternalPriceObservation(
            scryfall_id=self.printing_id,
            observed_on=observed_on,
            vendor=vendor,
            finish=finish,
            price_type=price_type,
            currency=currency,
            raw_price=Decimal(str(value)),
            provider="cardbase",
            captured_at=datetime.now(timezone.utc),
        ))

    def test_cardbase_tcgplayer_usd_fills_history_and_finishes(self):
        self.add_external(date(2026, 7, 1), "tcgplayer", "normal", "retail", "USD", 9.5)
        self.add_external(date(2026, 7, 1), "tcgplayer", "foil", "retail", "USD", 12.5)
        # These must never leak into the USD retail predictor.
        self.add_external(date(2026, 7, 1), "cardmarket", "normal", "retail", "EUR", 15.0)
        self.add_external(date(2026, 7, 1), "tcgplayer", "normal", "buylist", "USD", 7.0)
        self.db.commit()

        history = load_price_history_by_printing(self.db, [self.printing_id], date(2026, 6, 1))[self.printing_id]
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0].observed_on, date(2026, 7, 1))
        self.assertEqual(history[0].market_usd, Decimal("9.5"))
        self.assertEqual(history[0].foil_usd, Decimal("12.5"))
        self.assertEqual(history[0].provider, "cardbase")
        self.assertEqual(history[0].price_source, "tcgplayer_retail_historical")

    def test_existing_scryfall_daily_snapshot_wins_for_same_finish(self):
        self.db.add(PriceObservation(
            scryfall_id=self.printing_id,
            observed_on=date(2026, 7, 2),
            captured_at=datetime(2026, 7, 2, 16, tzinfo=timezone.utc),
            market_usd=Decimal("10.00"),
            provider="scryfall",
            price_source="tcgplayer_reported",
        ))
        self.add_external(date(2026, 7, 2), "tcgplayer", "normal", "retail", "USD", 11.0)
        self.add_external(date(2026, 7, 2), "tcgplayer", "etched", "retail", "USD", 13.0)
        self.db.commit()

        history = load_price_history_by_printing(self.db, [self.printing_id], date(2026, 6, 1))[self.printing_id]
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0].market_usd, Decimal("10.00"))
        self.assertEqual(history[0].etched_usd, Decimal("13.0"))
        self.assertEqual(history[0].provider, "scryfall+cardbase")

    def test_cutoff_is_applied_to_cardbase_history(self):
        self.add_external(date(2026, 5, 31), "tcgplayer", "normal", "retail", "USD", 8.0)
        self.add_external(date(2026, 6, 1), "tcgplayer", "normal", "retail", "USD", 8.5)
        self.db.commit()

        history = load_price_history_by_printing(self.db, [self.printing_id], date(2026, 6, 1))[self.printing_id]
        self.assertEqual([row.observed_on for row in history], [date(2026, 6, 1)])

    def test_empty_printing_list_returns_empty_history(self):
        self.assertEqual(load_price_history_by_printing(self.db, [], date(2026, 6, 1)), {})


if __name__ == "__main__":
    unittest.main()
