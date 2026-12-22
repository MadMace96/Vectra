import unittest
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database import Base
from app.market import load_price_history_by_printing
from app.models import PriceObservation, TrackedPrinting


class BatchedPriceHistoryTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine)
        now = datetime(2026, 12, 21, tzinfo=timezone.utc)
        self.session.add_all([
            TrackedPrinting(scryfall_id="printing-a", name="Alpha", active=True, created_at=now, last_seen_at=now),
            TrackedPrinting(scryfall_id="printing-b", name="Beta", active=True, created_at=now, last_seen_at=now),
        ])
        self.session.flush()
        self.session.add_all([
            PriceObservation(scryfall_id="printing-a", observed_on=date(2026, 12, 19), captured_at=now, market_usd=Decimal("10.00")),
            PriceObservation(scryfall_id="printing-a", observed_on=date(2026, 12, 20), captured_at=now, market_usd=Decimal("11.00")),
            PriceObservation(scryfall_id="printing-b", observed_on=date(2026, 12, 20), captured_at=now, foil_usd=Decimal("4.50")),
        ])
        self.session.commit()

    def tearDown(self):
        self.session.close()
        self.engine.dispose()

    def test_groups_ordered_history_for_multiple_printings(self):
        grouped = load_price_history_by_printing(
            self.session,
            ["printing-a", "printing-b"],
            date(2026, 12, 19),
        )
        self.assertEqual([row.market_usd for row in grouped["printing-a"]], [Decimal("10.0000"), Decimal("11.0000")])
        self.assertEqual(len(grouped["printing-b"]), 1)

    def test_cutoff_excludes_older_observations(self):
        grouped = load_price_history_by_printing(
            self.session,
            ["printing-a", "printing-b"],
            date(2026, 12, 20),
        )
        self.assertEqual(len(grouped["printing-a"]), 1)
        self.assertEqual(grouped["printing-a"][0].observed_on, date(2026, 12, 20))

    def test_empty_printing_list_returns_empty_without_query(self):
        self.assertEqual(load_price_history_by_printing(self.session, [], date(2026, 12, 19)), {})


if __name__ == "__main__":
    unittest.main()
