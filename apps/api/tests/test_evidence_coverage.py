import unittest
from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database import Base
from app.card_intelligence_models import CardOracleProfile, CardPrintingProfile, CardCollectibleProfile, CardCulturalSignal
from app.market_driver_models import CardMarketDriverObservation
from app.models import NewsEvent, PriceObservation, TrackedPrinting
from app.evidence_coverage import get_evidence_coverage


class EvidenceCoverageTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.db.add(CardOracleProfile(oracle_id="oracle-1", name="Fan Favorite"))
        self.db.add(TrackedPrinting(
            scryfall_id="printing-1", name="Fan Favorite", active=True,
        ))
        self.db.add(CardPrintingProfile(
            scryfall_id="printing-1", oracle_id="oracle-1", set_code="tst",
            rarity="mythic", finishes=["nonfoil"], reprint=False, promo=False,
            digital=False, frame_effects=[], updated_at=datetime.now(timezone.utc),
        ))
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_missing_evidence_is_not_reported_as_zero_demand(self):
        result = get_evidence_coverage("oracle-1", self.db)
        self.assertEqual(result["dimensions_total"], 7)
        self.assertEqual(result["dimensions"]["fandom"]["status"], "not_measured")
        self.assertEqual(result["dimensions"]["availability"]["status"], "not_measured")
        self.assertEqual(result["dimensions"]["scarcity"]["status"], "metadata_only")
        self.assertIn("Missing evidence is never treated as zero demand", result["interpretation"])

    def test_cultural_evidence_is_counted_separately(self):
        self.db.add(CardCulturalSignal(
            oracle_id="oracle-1", source="youtube", source_item_id="video-1",
            target_key="oracle:oracle-1", source_url="https://example.com/video",
            category="creator_attention", theme_tags=[], headline="Fan Favorite spotlight",
            observed_at=datetime.now(timezone.utc), evidence_confidence=0.8, metadata_json={},
        ))
        self.db.commit()
        result = get_evidence_coverage("oracle-1", self.db)
        self.assertEqual(result["dimensions"]["fandom"]["status"], "observed")
        self.assertEqual(result["dimensions"]["fandom"]["evidence_count"], 1)
        self.assertEqual(result["dimensions"]["fandom"]["sources"], ["youtube"])

    def test_catalyst_and_market_behavior_are_counted_with_source_attribution(self):
        now = datetime.now(timezone.utc)
        self.db.add(NewsEvent(
            url_hash="a" * 64, url="https://example.com/news", source="test-news",
            title="Fan Favorite mentioned", summary="", category="format_change",
            first_seen_at=now, matched_printings=[{"scryfall_id": "printing-1"}],
            match_type="title_mention",
        ))
        self.db.add(PriceObservation(
            scryfall_id="printing-1", observed_on=now.date(), captured_at=now,
            market_usd=12.50, provider="scryfall",
        ))
        self.db.commit()
        result = get_evidence_coverage("oracle-1", self.db)
        self.assertEqual(result["dimensions"]["catalyst"]["status"], "observed")
        self.assertEqual(result["dimensions"]["catalyst"]["sources"], ["test-news"])
        self.assertEqual(result["dimensions"]["market_behavior"]["status"], "observed")
        self.assertEqual(result["dimensions"]["market_behavior"]["evidence_count"], 1)
        self.assertEqual(result["dimensions"]["market_behavior"]["sources"], ["scryfall"])

    def test_market_driver_dimensions_are_counted_without_blending(self):
        now = datetime.now(timezone.utc)
        for dimension, provider in (("availability", "licensed-inventory"), ("scarcity", "research-feed")):
            self.db.add(CardMarketDriverObservation(
                oracle_id="oracle-1", card_name="Fan Favorite", dimension=dimension,
                signal_type="observed_metric", provider=provider,
                provider_observation_id=f"{provider}-1", observed_at=now,
                metric_name="sample_count", metric_value=1, metadata_json={},
            ))
        self.db.commit()
        result = get_evidence_coverage("oracle-1", self.db)
        self.assertEqual(result["dimensions"]["availability"]["status"], "observed")
        self.assertEqual(result["dimensions"]["availability"]["sources"], ["licensed-inventory"])
        self.assertEqual(result["dimensions"]["scarcity"]["status"], "observed")
        self.assertIn("research-feed", result["dimensions"]["scarcity"]["sources"])

    def test_printing_scoped_market_driver_is_included_in_oracle_coverage(self):
        now = datetime.now(timezone.utc)
        self.db.add(CardMarketDriverObservation(
            scryfall_id="printing-1", card_name="Fan Favorite", dimension="availability",
            signal_type="listing_depth", provider="licensed-inventory",
            provider_observation_id="printing-scoped-1", observed_at=now,
            metric_name="active_listing_count", metric_value=17, metadata_json={},
        ))
        self.db.commit()
        result = get_evidence_coverage("oracle-1", self.db)
        self.assertEqual(result["dimensions"]["availability"]["status"], "observed")
        self.assertEqual(result["dimensions"]["availability"]["evidence_count"], 1)
        self.assertEqual(result["dimensions"]["availability"]["sources"], ["licensed-inventory"])

    def test_route_is_registered_in_fastapi_openapi(self):
        from app.main import app
        self.assertIn("/api/v1/market/evidence-coverage/{oracle_id}", app.openapi()["paths"])


if __name__ == "__main__":
    unittest.main()
