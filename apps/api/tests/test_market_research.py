import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database import Base
from app.market import CulturalSignalBatchIn, CulturalSignalIn, get_market_research, ingest_cultural_signals, router
from app.models import CardbaseWorkerLease, NewsEvent, TrackedPrinting
from app.card_intelligence_models import CardCulturalSignal, CardOracleProfile


class MarketResearchSeparationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine)
        self.session.add(NewsEvent(
            url_hash="a" * 64,
            url="https://example.com/card-news",
            source="Example News",
            title="Example Card receives a reprint",
            summary="A new printing was announced.",
            category="reprint_watch",
            published_at=datetime(2026, 12, 20, tzinfo=timezone.utc),
            first_seen_at=datetime(2026, 12, 21, tzinfo=timezone.utc),
            matched_printings=[{"scryfall_id": "printing-1", "name": "Example Card", "set_code": "TST"}],
            match_type="title_mention",
        ))
        self.session.commit()

    def tearDown(self):
        self.session.close()
        self.engine.dispose()

    def test_research_read_returns_persisted_articles_without_network_or_writes(self):
        with patch("app.market.httpx.AsyncClient") as client:
            with patch.object(self.session, "commit") as commit:
                result = get_market_research(limit=10, db=self.session)

        client.assert_not_called()
        commit.assert_not_called()
        self.assertEqual(result["collection_status"], "read_only")
        self.assertEqual(result["new_events_archived"], 0)
        self.assertEqual(result["total_archived_events"], 1)
        self.assertEqual(result["articles"][0]["matched_cards"], ["Example Card"])
        self.assertEqual(result["articles"][0]["match_type"], "title_mention")

    def test_market_status_exposes_read_only_pipeline_stage_checkpoints(self):
        from app.market import market_status

        with patch.object(self.session, "commit") as commit:
            result = market_status(db=self.session)

        commit.assert_not_called()
        pipeline = result["pipeline"]
        self.assertIsNone(pipeline["cardbase"]["latest_job"])
        self.assertFalse(pipeline["cardbase"]["worker_lease"]["active"])
        self.assertEqual(pipeline["research"]["archived_events"], 1)
        self.assertEqual(pipeline["supply"]["oracle_profiles"], 0)
        self.assertEqual(pipeline["forecast_snapshots"]["total_snapshot_rows"], 0)
        self.assertIsNone(pipeline["forecast_snapshots"]["latest_run"])
        self.assertNotIn("owner_token", str(pipeline))

    def test_market_status_handles_test_databases_without_migration_ledger(self):
        from app.market import market_status

        result = market_status(db=self.session)
        self.assertIsNone(result["pipeline"]["database_schema_revision"])

    def test_market_status_reports_active_lease_without_exposing_owner_token(self):
        from app.market import market_status
        from datetime import timedelta
        now = datetime.now(timezone.utc)
        self.session.add(CardbaseWorkerLease(
            lease_name="cardbase-import",
            owner_token="sensitive-worker-token",
            job_id=42,
            expires_at=now + timedelta(minutes=5),
            heartbeat_at=now,
            updated_at=now,
        ))
        self.session.commit()

        result = market_status(db=self.session)
        lease = result["pipeline"]["cardbase"]["worker_lease"]
        self.assertTrue(lease["active"])
        self.assertEqual(lease["job_id"], 42)
        self.assertNotIn("sensitive-worker-token", str(result))

    def test_cultural_signal_ingestion_is_idempotent_and_keeps_provenance(self):
        self.session.add(TrackedPrinting(
            scryfall_id="printing-cultural-1",
            name="Example Card",
            active=True,
            scope="market",
        ))
        self.session.commit()
        observed = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)
        payload = CulturalSignalBatchIn(observations=[CulturalSignalIn(
            scryfall_id="printing-cultural-1",
            source="Example Community",
            source_item_id="post-123",
            source_url="https://example.com/posts/123",
            category="deck_adoption",
            theme_tags=["merfolk", "commander"],
            headline="Example Card appears in more Commander lists",
            published_at=observed,
            observed_at=observed,
            engagement_count=250,
            mention_count=12,
            sentiment=0.4,
            evidence_confidence=0.8,
        )])
        first = ingest_cultural_signals(payload, self.session)
        second = ingest_cultural_signals(payload, self.session)
        rows = self.session.query(CardCulturalSignal).all()
        self.assertEqual(first["inserted"], 1)
        self.assertEqual(second["updated"], 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].target_key, "printing:printing-cultural-1")
        self.assertEqual(rows[0].source_url, "https://example.com/posts/123")
        self.assertEqual(rows[0].mention_count, 12)
        self.assertEqual(rows[0].theme_tags, ["merfolk", "commander"])

    def test_cultural_signal_ingestion_resolves_oracle_targets_and_skips_unknown_cards(self):
        self.session.add(CardOracleProfile(oracle_id="oracle-cultural-1", name="Example Oracle Card"))
        self.session.commit()
        observed = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)
        payload = CulturalSignalBatchIn(observations=[
            CulturalSignalIn(
                oracle_id="oracle-cultural-1",
                source="Deck Index",
                source_item_id="deck-1",
                source_url="https://example.com/decks/1",
                category="deck_adoption",
                headline="Oracle card adoption",
                observed_at=observed,
                mention_count=4,
            ),
            CulturalSignalIn(
                oracle_id="missing-oracle",
                source="Deck Index",
                source_item_id="deck-2",
                source_url="https://example.com/decks/2",
                category="deck_adoption",
                headline="Unknown card",
                observed_at=observed,
            ),
        ])
        result = ingest_cultural_signals(payload, self.session)
        self.assertEqual(result["inserted"], 1)
        self.assertEqual(result["skipped_unknown_card"], 1)
        row = self.session.query(CardCulturalSignal).one()
        self.assertEqual(row.target_key, "oracle:oracle-cultural-1")

    def test_cultural_signal_schema_rejects_missing_target_or_naive_timestamp(self):
        with self.assertRaises(ValueError):
            CulturalSignalIn(
                source="Example",
                source_item_id="1",
                source_url="https://example.com/1",
                category="deck_adoption",
                headline="No target",
                observed_at=datetime(2026, 12, 22, 12),
            )
        with self.assertRaises(ValueError):
            CulturalSignalIn(
                scryfall_id="printing-cultural-1",
                source="Example",
                source_item_id="2",
                source_url="https://example.com/2",
                category="deck_adoption",
                headline="Naive timestamp",
                observed_at=datetime(2026, 12, 22, 12),
            )

    def test_external_collection_is_a_separate_authenticated_post_route(self):
        routes = {
            (route.path, method)
            for route in router.routes
            for method in (getattr(route, "methods", None) or set())
        }
        self.assertIn(("/api/v1/market/research", "GET"), routes)
        self.assertIn(("/api/v1/market/research/collect", "POST"), routes)
        self.assertIn(("/api/v1/market/cultural-signals/ingest", "POST"), routes)


if __name__ == "__main__":
    unittest.main()
