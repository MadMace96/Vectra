import unittest
from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database import Base
from app.card_intelligence_models import CardOracleProfile, CardPrintingProfile, CardCollectibleProfile, CardCulturalSignal
from app.evidence_coverage import get_evidence_coverage


class EvidenceCoverageTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.db.add(CardOracleProfile(oracle_id="oracle-1", name="Fan Favorite"))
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


if __name__ == "__main__":
    unittest.main()
