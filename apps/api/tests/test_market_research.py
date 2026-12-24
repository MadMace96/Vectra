import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.database import Base
from app.market import get_market_research, router
from app.models import CardbaseWorkerLease, NewsEvent, TrackedPrinting
from app.card_intelligence_models import CardOracleProfile, CardPrintingProfile, CardSynergyObservation
from app.card_intelligence import get_synergy_observations
from app.research_candidates import refresh_from_news_synergies, router as research_candidates_router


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


    def test_news_synergy_refresh_persists_neutral_idempotent_relationships(self):
        self.session.add_all([
            TrackedPrinting(scryfall_id="printing-1", name="Merfolk Commander", active=True, scope="market"),
            TrackedPrinting(scryfall_id="printing-2", name="Merfolk Support", active=True, scope="market"),
            CardOracleProfile(
                oracle_id="oracle-source",
                name="Merfolk Commander",
                type_line="Legendary Creature — Merfolk",
                oracle_text="Whenever a Merfolk enters the battlefield, draw a card.",
                color_identity=["U"],
                mechanical_roles=["creature_synergy"],
            ),
            CardOracleProfile(
                oracle_id="oracle-candidate",
                name="Merfolk Support",
                type_line="Creature — Merfolk",
                oracle_text="Merfolk you control get +1/+1.",
                color_identity=["U"],
                mechanical_roles=["creature_card"],
            ),
        ])
        self.session.flush()
        self.session.add_all([
            CardPrintingProfile(
                scryfall_id="printing-1",
                oracle_id="oracle-source",
                set_code="tst",
                collector_number="1",
                finishes=["nonfoil"],
            ),
            CardPrintingProfile(
                scryfall_id="printing-2",
                oracle_id="oracle-candidate",
                set_code="tst",
                collector_number="2",
                finishes=["nonfoil"],
            ),
        ])
        self.session.commit()

        result = refresh_from_news_synergies(days=30, limit=100, per_source_limit=15, db=self.session)
        self.assertEqual(result["synergy_observations_refreshed"], 1)
        row = self.session.scalar(select(CardSynergyObservation))
        self.assertEqual(row.source_oracle_id, "oracle-source")
        self.assertEqual(row.candidate_oracle_id, "oracle-candidate")
        self.assertEqual(row.source_event_hash, "a" * 64)
        self.assertIn("merfolk", row.shared_themes)
        visible = get_synergy_observations("oracle-candidate", 50, self.session)
        self.assertEqual(visible["count"], 1)
        self.assertEqual(visible["observations"][0]["source_name"], "Merfolk Commander")
        self.assertEqual(visible["observations"][0]["candidate_name"], "Merfolk Support")

        refreshed_again = refresh_from_news_synergies(days=30, limit=100, per_source_limit=15, db=self.session)
        self.assertEqual(refreshed_again["synergy_observations_refreshed"], 1)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(CardSynergyObservation)), 1)

    def test_news_synergy_refresh_is_a_protected_post_route(self):
        routes = {
            (route.path, method)
            for route in research_candidates_router.routes
            for method in (getattr(route, "methods", None) or set())
        }
        self.assertIn(("/api/v1/market/research-candidates/refresh-from-news-synergies", "POST"), routes)

    def test_external_collection_is_a_separate_authenticated_post_route(self):
        routes = {
            (route.path, method)
            for route in router.routes
            for method in (getattr(route, "methods", None) or set())
        }
        self.assertIn(("/api/v1/market/research", "GET"), routes)
        self.assertIn(("/api/v1/market/research/collect", "POST"), routes)


if __name__ == "__main__":
    unittest.main()
