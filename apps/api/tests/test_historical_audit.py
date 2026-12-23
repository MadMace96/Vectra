import unittest
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.database import Base
from app.market import get_historical_market_move_audit
from app.models import ExternalPriceObservation, NewsEvent, TrackedPrinting, utc_now

from app.historical_audit import (
    attach_catalyst_evidence,
    attach_market_driver_evidence,
    detect_historical_price_moves,
    price_segment,
    summarize_historical_moves,
)


class HistoricalAuditTests(unittest.TestCase):
    def setUp(self):
        self.as_of = date(2026, 12, 23)
        self.cutoff = date(2026, 1, 1)

    def test_detects_spike_and_dip_and_segments_by_starting_price(self):
        series = {
            "cheap": {
                "name": "Cheap Breakout",
                "points": [
                    {"date": "2026-03-01", "price": 0.50, "finish": "normal"},
                    {"date": "2026-03-08", "price": 1.00, "finish": "normal"},
                    {"date": "2026-04-01", "price": 1.00, "finish": "normal"},
                    {"date": "2026-04-08", "price": 0.60, "finish": "normal"},
                ],
            }
        }
        moves = detect_historical_price_moves(
            series, cutoff=self.cutoff, as_of=self.as_of,
            window_days=7, min_move_pct=30, min_start_price=0.25,
        )
        self.assertEqual({item["direction"] for item in moves}, {"spike", "dip"})
        self.assertEqual({item["price_segment"] for item in moves}, {"under_1", "1_to_5"})
        self.assertEqual(sorted(item["change_pct"] for item in moves), [-40.0, 100.0])

    def test_event_cap_preserves_multiple_price_segments(self):
        series = {
            "cheap-a": {
                "name": "Cheap A",
                "points": [
                    {"date": "2026-01-01", "price": 0.50},
                    {"date": "2026-01-08", "price": 2.00},
                ],
            },
            "cheap-b": {
                "name": "Cheap B",
                "points": [
                    {"date": "2026-02-01", "price": 0.50},
                    {"date": "2026-02-08", "price": 2.00},
                ],
            },
            "mid": {
                "name": "Mid Price",
                "points": [
                    {"date": "2026-03-01", "price": 10.00},
                    {"date": "2026-03-08", "price": 15.00},
                ],
            },
        }
        moves = detect_historical_price_moves(
            series, cutoff=self.cutoff, as_of=self.as_of,
            window_days=7, min_move_pct=30, max_events=2,
        )
        self.assertEqual(len(moves), 2)
        self.assertEqual({item["price_segment"] for item in moves}, {"under_1", "5_to_20"})

    def test_suppresses_overlapping_windows_for_same_printing(self):
        series = {
            "card": {
                "name": "One sustained move",
                "points": [
                    {"date": "2026-01-01", "price": 1},
                    {"date": "2026-01-02", "price": 1.1},
                    {"date": "2026-01-08", "price": 2},
                    {"date": "2026-01-09", "price": 2.1},
                ],
            }
        }
        moves = detect_historical_price_moves(
            series, cutoff=self.cutoff, as_of=self.as_of,
            window_days=7, min_move_pct=30,
        )
        self.assertEqual(len(moves), 1)
        self.assertEqual(moves[0]["start_date"], "2026-01-01")

    def test_ignores_future_prices_and_tiny_starting_prices(self):
        series = {
            "card": {
                "name": "Thin micro-price",
                "points": [
                    {"date": "2026-12-01", "price": 0.01},
                    {"date": "2026-12-08", "price": 1.00},
                    {"date": "2027-01-01", "price": 5.00},
                ],
            }
        }
        moves = detect_historical_price_moves(
            series, cutoff=self.cutoff, as_of=self.as_of,
            window_days=7, min_move_pct=30, min_start_price=0.25,
        )
        self.assertEqual(moves, [])

    def test_adjacent_spike_and_reversal_are_both_preserved(self):
        series = {
            "card": {
                "name": "Spike then reversal",
                "points": [
                    {"date": "2026-01-01", "price": 1},
                    {"date": "2026-01-08", "price": 2},
                    {"date": "2026-01-15", "price": 1},
                ],
            }
        }
        moves = detect_historical_price_moves(
            series, cutoff=self.cutoff, as_of=self.as_of,
            window_days=7, min_move_pct=30,
        )
        self.assertEqual({item["direction"] for item in moves}, {"spike", "dip"})

    def test_same_day_finish_alias_prefers_normal(self):
        series = {
            "card": {
                "name": "Finish aliases",
                "points": [
                    {"date": "2026-01-01", "price": 10, "finish": "foil"},
                    {"date": "2026-01-01", "price": 5, "finish": "normal"},
                    {"date": "2026-01-08", "price": 7, "finish": "normal"},
                ],
            }
        }
        moves = detect_historical_price_moves(
            series, cutoff=self.cutoff, as_of=self.as_of,
            window_days=7, min_move_pct=30,
        )
        self.assertEqual(len(moves), 1)
        self.assertEqual(moves[0]["start_price"], 5)
        self.assertEqual(moves[0]["finish"], "normal")

    def test_same_day_catalyst_is_not_assumed_to_precede_daily_price_move(self):
        move = {
            "printing_id": "card-same-day",
            "start_date": "2026-06-10",
            "end_date": "2026-06-17",
            "direction": "spike",
            "change_pct": 80,
            "price_segment": "1_to_5",
        }
        event = {
            "title": "Same-day article",
            "published_at": "2026-06-10T08:00:00+00:00",
            "first_seen_at": "2026-06-10T10:00:00+00:00",
            "matched_printings": [{"scryfall_id": "card-same-day"}],
        }
        result = attach_catalyst_evidence([move], [event])
        self.assertEqual(result[0]["catalyst_status"], "retrospective_leads_only")
        self.assertEqual(
            result[0]["catalyst_leads"][0]["evidence_status"],
            "retrospective_only_not_known_to_vectra",
        )

    def test_exact_normal_finish_precedes_nonfoil_alias(self):
        series = {
            "card": {
                "name": "Canonical finish",
                "points": [
                    {"date": "2026-01-01", "price": 10, "finish": "nonfoil"},
                    {"date": "2026-01-01", "price": 5, "finish": "normal"},
                    {"date": "2026-01-08", "price": 7, "finish": "normal"},
                ],
            }
        }
        moves = detect_historical_price_moves(
            series, cutoff=self.cutoff, as_of=self.as_of,
            window_days=7, min_move_pct=30,
        )
        self.assertEqual(moves[0]["start_price"], 5)
        self.assertEqual(moves[0]["finish"], "normal")

    def test_catalyst_is_known_only_if_first_seen_before_move(self):
        move = {
            "printing_id": "card-1",
            "start_date": "2026-06-10",
            "end_date": "2026-06-17",
            "direction": "spike",
            "change_pct": 80,
            "price_segment": "1_to_5",
        }
        events = [
            {
                "title": "Known catalyst",
                "source": "test",
                "category": "new_commander",
                "published_at": "2026-06-08T12:00:00+00:00",
                "first_seen_at": "2026-06-09T12:00:00+00:00",
                "matched_printings": [{"scryfall_id": "card-1"}],
            },
            {
                "title": "Discovered too late",
                "source": "test",
                "category": "market_commentary",
                "published_at": "2026-06-08T12:00:00+00:00",
                "first_seen_at": "2026-06-12T12:00:00+00:00",
                "matched_printings": [{"scryfall_id": "card-1"}],
            },
        ]
        enriched = attach_catalyst_evidence([move], events)
        self.assertEqual(enriched[0]["catalyst_status"], "known_before_move")
        statuses = {item["title"]: item["evidence_status"] for item in enriched[0]["catalyst_leads"]}
        self.assertEqual(statuses["Known catalyst"], "known_before_move")
        self.assertEqual(statuses["Discovered too late"], "retrospective_only_not_known_to_vectra")

    def test_no_matched_event_is_not_claimed_as_no_catalyst(self):
        move = {
            "printing_id": "missing",
            "start_date": "2026-06-10",
            "end_date": "2026-06-17",
            "direction": "dip",
            "change_pct": -40,
            "price_segment": "5_to_20",
        }
        enriched = attach_catalyst_evidence([move], [])
        self.assertEqual(enriched[0]["catalyst_status"], "no_archived_match")
        self.assertIn("does not mean no catalyst existed", enriched[0]["causation_warning"])

    def test_driver_evidence_respects_observed_and_retrieved_timestamps(self):
        move = {
            "printing_id": "driver-card",
            "start_date": "2026-06-10",
            "end_date": "2026-06-17",
            "direction": "spike",
            "change_pct": 80,
            "price_segment": "1_to_5",
        }
        observations = [
            {
                "scryfall_id": "driver-card",
                "dimension": "play",
                "signal_type": "commander_adoption",
                "provider": "test",
                "metric_name": "deck_inclusion",
                "metric_value": 12,
                "confidence": 0.8,
                "observed_at": datetime(2026, 6, 8, 12, tzinfo=timezone.utc),
                "retrieved_at": datetime(2026, 6, 9, 12, tzinfo=timezone.utc),
            },
            {
                "scryfall_id": "driver-card",
                "dimension": "supply",
                "signal_type": "reprint_risk",
                "provider": "test",
                "metric_name": "reprint_mention",
                "metric_value": 1,
                "confidence": 0.9,
                "observed_at": datetime(2026, 6, 8, 12, tzinfo=timezone.utc),
                "retrieved_at": datetime(2026, 6, 12, 12, tzinfo=timezone.utc),
            },
            {
                "scryfall_id": "driver-card",
                "dimension": "competitive",
                "signal_type": "tournament_result",
                "provider": "test",
                "metric_name": "top8_copies",
                "metric_value": 4,
                "confidence": 0.7,
                "observed_at": datetime(2026, 6, 12, 12, tzinfo=timezone.utc),
                "retrieved_at": datetime(2026, 6, 12, 13, tzinfo=timezone.utc),
            },
        ]
        enriched = attach_market_driver_evidence([move], observations)
        self.assertEqual(enriched[0]["driver_evidence_status"], "known_before_move")
        statuses = {item["signal_type"]: item["evidence_status"] for item in enriched[0]["driver_evidence"]}
        self.assertEqual(statuses["commander_adoption"], "known_before_move")
        self.assertEqual(statuses["reprint_risk"], "retrospective_only_not_known_to_vectra")
        self.assertEqual(statuses["tournament_result"], "observed_after_move")

    def test_summary_keeps_spikes_and_dips_separate(self):
        moves = [
            {"direction": "spike", "price_segment": "under_1", "change_pct": 100, "catalyst_status": "known_before_move"},
            {"direction": "dip", "price_segment": "under_1", "change_pct": -40, "catalyst_status": "no_archived_match"},
        ]
        result = summarize_historical_moves(
            moves, printings_checked=10, price_points_loaded=500,
            cutoff=self.cutoff, as_of=self.as_of, window_days=7, min_move_pct=30,
        )
        self.assertEqual(result["spikes"], 1)
        self.assertEqual(result["dips"], 1)
        self.assertEqual(len(result["segment_direction_breakdown"]), 2)
        self.assertEqual(price_segment(10), "5_to_20")


class HistoricalAuditEndpointTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.today = utc_now().date()
        self.start_day = self.today - timedelta(days=14)
        self.end_day = self.start_day + timedelta(days=7)
        self.printing_id = "00000000-0000-0000-0000-000000000777"
        self.db.add(TrackedPrinting(
            scryfall_id=self.printing_id,
            name="Endpoint Breakout",
            scope="market",
            active=True,
            created_at=datetime.combine(self.start_day, datetime.min.time(), tzinfo=timezone.utc),
            last_seen_at=utc_now(),
        ))
        self.db.add_all([
            ExternalPriceObservation(
                scryfall_id=self.printing_id,
                vendor="tcgplayer",
                finish="normal",
                price_type="retail",
                currency="USD",
                observed_on=self.start_day,
                raw_price=1.00,
                provider="mtgjson",
                captured_at=utc_now(),
            ),
            ExternalPriceObservation(
                scryfall_id=self.printing_id,
                vendor="tcgplayer",
                finish="normal",
                price_type="retail",
                currency="USD",
                observed_on=self.end_day,
                raw_price=2.00,
                provider="mtgjson",
                captured_at=utc_now(),
            ),
            ExternalPriceObservation(
                scryfall_id=self.printing_id,
                vendor="tcgplayer",
                finish="foil",
                price_type="retail",
                currency="USD",
                observed_on=self.start_day,
                raw_price=20.00,
                provider="mtgjson",
                captured_at=utc_now(),
            ),
            ExternalPriceObservation(
                scryfall_id=self.printing_id,
                vendor="tcgplayer",
                finish="foil",
                price_type="retail",
                currency="USD",
                observed_on=self.end_day,
                raw_price=30.00,
                provider="mtgjson",
                captured_at=utc_now(),
            ),
        ])
        self.db.add(NewsEvent(
            url_hash="f" * 64,
            url="https://example.com/endpoint-catalyst",
            source="test",
            title="Endpoint Breakout new commander synergy",
            summary="",
            category="new_commander",
            published_at=datetime.combine(self.start_day - timedelta(days=2), datetime.min.time(), tzinfo=timezone.utc),
            first_seen_at=datetime.combine(self.start_day - timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc),
            matched_printings=[{"scryfall_id": self.printing_id, "name": "Endpoint Breakout"}],
            match_type="title_mention",
        ))
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def test_read_only_endpoint_returns_market_move_and_catalyst_timing(self):
        result = get_historical_market_move_audit(
            days=365, limit=500, window_days=7, min_move_pct=30.0,
            min_start_price=0.25, max_events=100, db=self.db,
        )
        self.assertEqual(result["status"], "observations_available")
        self.assertEqual(result["printings_checked"], 1)
        self.assertEqual(result["price_points_loaded"], 4)
        self.assertEqual(result["moves_returned"], 2)
        self.assertEqual(result["spikes"], 2)
        self.assertEqual(result["dips"], 0)
        self.assertEqual(result["events"][0]["catalyst_status"], "known_before_move")
        self.assertEqual({item["finish"] for item in result["events"]}, {"normal", "foil"})
        self.assertEqual(result["printings_with_price_history"], 1)
        self.assertEqual(result["price_series_with_history"], 2)
        self.assertEqual(result["printings_with_price_history_by_finish"], {"normal": 1, "foil": 1, "etched": 0})
        self.assertEqual(result["earliest_price_observation"], self.start_day.isoformat())
        self.assertEqual(result["latest_price_observation"], self.end_day.isoformat())




if __name__ == "__main__":
    unittest.main()
