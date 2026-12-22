import unittest
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.database import Base
from app.market import MARKET_FORECAST_MODEL_VERSION, router, snapshot_market_forecasts
from app.models import ForecastSnapshot, ForecastSnapshotRun, TrackedPrinting


class ForecastSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        now = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)
        self.printing_ids = [
            "00000000-0000-0000-0000-000000000001",
            "00000000-0000-0000-0000-000000000002",
        ]
        self.db.add_all([
            TrackedPrinting(
                scryfall_id=printing_id,
                name=f"Snapshot Card {index}",
                active=True,
                created_at=now,
                last_seen_at=now,
            )
            for index, printing_id in enumerate(self.printing_ids)
        ])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def forecast(self, printing_id, watermark, change):
        return {
            "status": "forecast",
            "printing_id": printing_id,
            "name": "Snapshot Card",
            "set_code": "TST",
            "as_of": "2026-12-22",
            "price_finish": "normal",
            "input_watermark": watermark,
            "latest_price": 10.0,
            "projected_price": 10.0 * (1 + change / 100),
            "projected_change_pct": change,
            "price_only_projected_change_pct": change - 1.0,
            "news_adjusted_projected_change_pct": change,
            "news_catalyst_score": 1.0,
            "change_7d_pct": 5.0,
            "change_30d_pct": 8.0,
            "volatility_pct": 2.0,
            "observations": 90,
            "history_days": 90,
            "confidence_pct": 62,
            "signal": "upside_watch",
            "news_catalysts": [{"title": "Example demand story", "impact_points": 1.0}],
        }

    def test_snapshot_collection_is_an_authenticated_post_route(self):
        route = next(
            route for route in router.routes
            if route.path == "/api/v1/market/forecasts/snapshot" and "POST" in (route.methods or set())
        )
        self.assertTrue(route.dependencies)

    def test_daily_snapshot_is_immutable_and_idempotent(self):
        payload = {
            "tracked": 2,
            "forecast_ready": 2,
            "signals": [
                self.forecast(self.printing_ids[0], "2026-12-22T15:30:00+00:00", 12.5),
                self.forecast(self.printing_ids[1], "2026-12-22T16:00:00+00:00", -8.0),
            ],
        }
        with patch("app.market.build_market_signals_payload", return_value=payload) as build:
            created = snapshot_market_forecasts(self.db)
            repeated = snapshot_market_forecasts(self.db)

        build.assert_called_once_with(self.db, limit=50, days=90)
        self.assertEqual(created["status"], "created")
        self.assertEqual(created["snapshots_saved"], 2)
        self.assertEqual(created["model_version"], MARKET_FORECAST_MODEL_VERSION)
        self.assertEqual(repeated["status"], "already_exists")
        self.assertEqual(repeated["run_id"], created["run_id"])

        run = self.db.get(ForecastSnapshotRun, created["run_id"])
        snapshots = list(self.db.scalars(
            select(ForecastSnapshot).where(ForecastSnapshot.run_id == run.id)
        ).all())
        self.assertEqual(run.status, "completed")
        self.assertEqual(run.tracked_count, 2)
        self.assertEqual(run.forecast_ready_count, 2)
        self.assertEqual(run.snapshot_count, 2)
        self.assertEqual(run.selection_policy, "top_50_absolute_projected_change")
        self.assertEqual(run.source_watermark.replace(tzinfo=timezone.utc), datetime(2026, 12, 22, 16, tzinfo=timezone.utc))
        self.assertEqual(len(snapshots), 2)
        self.assertEqual(snapshots[0].price_finish, "normal")
        self.assertEqual(snapshots[0].latest_price, Decimal("10.0000"))
        self.assertEqual(snapshots[0].feature_snapshot["change_7d_pct"], 5.0)
        self.assertEqual(snapshots[0].forecast_payload["news_catalysts"][0]["title"], "Example demand story")


if __name__ == "__main__":
    unittest.main()
