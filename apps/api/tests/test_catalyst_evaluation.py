import unittest
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database import Base
from app.market import evaluate_news_catalysts
from app.models import NewsEvent, PriceObservation, TrackedPrinting


class CatalystEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.first_seen = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def add_observation(self, printing_id, day_offset, hour_offset, price):
        captured = self.first_seen + timedelta(days=day_offset, hours=hour_offset)
        self.db.add(PriceObservation(
            scryfall_id=printing_id,
            observed_on=(self.first_seen + timedelta(days=day_offset)).date(),
            captured_at=captured,
            market_usd=price,
        ))

    def test_uses_first_usable_baseline_and_horizon_prices(self):
        printing_ids = [
            "00000000-0000-0000-0000-000000000001",
            "00000000-0000-0000-0000-000000000002",
        ]
        matched = []
        for index, printing_id in enumerate(printing_ids):
            self.db.add(TrackedPrinting(
                scryfall_id=printing_id,
                name=f"Test Card {index}",
                active=True,
                created_at=self.first_seen,
                last_seen_at=self.first_seen,
            ))
            matched.append({"scryfall_id": printing_id, "name": f"Test Card {index}", "set_code": "tst"})
            # An earlier captured row has no usable price and must not block baseline selection.
            self.add_observation(printing_id, 0, 1, None)
            self.add_observation(printing_id, 1, 1, 10.0)
            # The first row beyond the 7-day target is also unusable.
            self.add_observation(printing_id, 7, 1, None)
            self.add_observation(printing_id, 8, 1, 12.0 if index == 0 else 10.0)

        self.db.add(NewsEvent(
            url_hash="a" * 64,
            url="https://example.com/news",
            source="test",
            title="Test cards mentioned",
            summary="",
            category="market_commentary",
            first_seen_at=self.first_seen,
            matched_printings=matched,
            match_type="title_mention",
        ))
        self.db.commit()

        result = evaluate_news_catalysts(limit=500, db=self.db)
        seven_day = result["summary"]["7"]
        self.assertEqual(seven_day["samples"], 2)
        self.assertEqual(seven_day["average_change_pct"], 10.0)
        self.assertEqual(seven_day["median_change_pct"], 10.0)
        self.assertEqual(seven_day["positive_share_pct"], 50.0)
        self.assertEqual(seven_day["negative_share_pct"], 0.0)
        self.assertEqual(result["status"], "observations_available")
        self.assertEqual(result["recent_samples"]["7"][0]["baseline_price"], 10.0)
        self.assertIn(result["recent_samples"]["7"][0]["outcome_price"], (10.0, 12.0))


if __name__ == "__main__":
    unittest.main()
