import unittest
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.market_driver_models import CardMarketDriverObservation
from app.market_drivers import AdoptionSnapshotIn, DriverObservationIn, card_market_drivers, record_adoption_snapshot, record_driver_observation, summarize_adoption_trends, market_adoption_trends


class MarketDriverEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(bind=self.engine)

    def tearDown(self):
        self.engine.dispose()

    def payload(self, **overrides):
        values = {
            "oracle_id": "oracle-fan-favorite",
            "scryfall_id": "printing-special",
            "card_name": "Beloved Character",
            "dimension": "fandom",
            "signal_type": "franchise_search_interest",
            "provider": "test-source",
            "provider_observation_id": "obs-001",
            "observed_at": datetime.now(timezone.utc),
            "metric_name": "relative_search_index",
            "metric_value": 82,
            "metric_unit": "index",
            "normalized_score": 0.7,
            "confidence": 0.8,
            "source_url": "https://example.org/source",
            "metadata": {"scope": "illustrative test only"},
        }
        values.update(overrides)
        return DriverObservationIn(**values)

    def test_observations_are_idempotent_and_preserve_separate_dimensions(self):
        with self.factory() as db:
            result = record_driver_observation(self.payload(), db)
            self.assertEqual(result["status"], "recorded")
            updated = record_driver_observation(
                self.payload(metric_value=91, normalized_score=0.85), db
            )
            self.assertEqual(updated["observation_id"], result["observation_id"])
            record_driver_observation(
                self.payload(
                    dimension="play",
                    signal_type="competitive_adoption",
                    provider_observation_id="obs-002",
                    metric_name="deck_adoption_pct",
                    metric_value=14.5,
                    normalized_score=0.3,
                ),
                db,
            )
            self.assertEqual(
                db.scalar(select(func.count()).select_from(CardMarketDriverObservation)),
                2,
            )
            result = card_market_drivers("oracle-fan-favorite", 180, 100, db)
            self.assertEqual(result["observation_count"], 2)
            self.assertEqual(result["evidence_by_dimension"], {"play": 1, "fandom": 1})
            fandom = next(row for row in result["observations"] if row["dimension"] == "fandom")
            self.assertEqual(fandom["metric_value"], 91.0)
            self.assertEqual(fandom["normalized_score"], 0.85)

    def adoption_payload(self, **overrides):
        values = {
            "oracle_id": "oracle-adoption",
            "scryfall_id": "printing-adoption",
            "card_name": "Emerging Card",
            "provider": "commander-deck-sample",
            "provider_observation_id": "adoption-001",
            "observed_at": datetime.now(timezone.utc),
            "window_days": 30,
            "distinct_deck_count": 25,
            "sampled_deck_count": 500,
            "independent_builder_count": 20,
            "sampling_method": "public_decklists_rolling_30d_v1",
            "source_url": "https://example.org/decks",
        }
        values.update(overrides)
        return AdoptionSnapshotIn(**values)

    def test_adoption_snapshot_records_normalized_distinct_deck_inclusion(self):
        with self.factory() as db:
            result = record_adoption_snapshot(self.adoption_payload(), db)
            self.assertEqual(result["status"], "recorded")
            self.assertEqual(result["metric_name"], "deck_inclusion_pct")
            self.assertEqual(result["metric_value"], 5.0)
            self.assertEqual(result["distinct_deck_count"], 25)
            row = db.scalar(select(CardMarketDriverObservation))
            self.assertEqual(row.dimension, "play")
            self.assertEqual(row.signal_type, "deck_adoption_snapshot")
            self.assertEqual(row.metadata_json["sampling_method"], "public_decklists_rolling_30d_v1")
            self.assertEqual(row.metadata_json["independent_builder_count"], 20)

    def test_adoption_trend_requires_full_comparable_window_and_reports_inclusion_growth(self):
        with self.factory() as db:
            now = datetime.now(timezone.utc)
            record_adoption_snapshot(
                self.adoption_payload(
                    provider_observation_id="adoption-prior",
                    observed_at=now - timedelta(days=30),
                    distinct_deck_count=10,
                    sampled_deck_count=500,
                    independent_builder_count=8,
                ),
                db,
            )
            record_adoption_snapshot(
                self.adoption_payload(
                    provider_observation_id="adoption-current",
                    observed_at=now,
                    distinct_deck_count=20,
                    sampled_deck_count=500,
                    independent_builder_count=15,
                ),
                db,
            )
            result = card_market_drivers("oracle-adoption", 180, 100, db)
            self.assertEqual(len(result["adoption_trends"]), 1)
            trend = result["adoption_trends"][0]
            self.assertEqual(trend["status"], "accelerating")
            self.assertEqual(trend["prior_inclusion_pct"], 2.0)
            self.assertEqual(trend["current_inclusion_pct"], 4.0)
            self.assertEqual(trend["growth_pct"], 100.0)
            market_wide = market_adoption_trends(180, 50, db)
            self.assertTrue(market_wide["market_wide"])
            self.assertEqual(market_wide["cards_with_adoption_evidence"], 1)
            self.assertEqual(market_wide["cards"][0]["card_name"], "Emerging Card")

    def test_adoption_snapshot_rejects_impossible_sample_counts(self):
        with self.assertRaises(ValueError):
            self.adoption_payload(distinct_deck_count=501)
        with self.assertRaises(ValueError):
            self.adoption_payload(independent_builder_count=26)

    def test_unbounded_scores_are_rejected_by_schema(self):
        with self.assertRaises(ValueError):
            self.payload(normalized_score=1.5)

    def test_card_must_be_identified(self):
        with self.assertRaises(ValueError):
            self.payload(oracle_id=None, scryfall_id=None)


if __name__ == "__main__":
    unittest.main()
