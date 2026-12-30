import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock, patch

from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import Base
from app.market import MARKET_UNIVERSE_PAGES_PER_QUERY, MARKET_UNIVERSE_QUERIES, RECENT_RELEASE_LOOKBACK_DAYS, _interrupt_stale_market_ingestions, _market_price_history_coverage, _record_market_ingestion_failure, _scryfall_search_total, build_canonical_market_series, build_market_signals_payload, evaluate_market_model, load_catalyst_category_priors, load_price_history_by_printing, summarize_market_evaluations
from app.models import ExternalPriceObservation, IngestionRun, NewsEvent, PriceObservation, TrackedPrinting
from app.card_intelligence_models import CardCulturalSignal, CardOracleProfile, CardPrintingProfile


class MarketUniverseCoverageTests(unittest.TestCase):
    def test_discovery_includes_commander_and_major_competitive_formats(self):
        queries = [item["q"] for item in MARKET_UNIVERSE_QUERIES]
        for fmt in ("standard", "pioneer", "modern", "legacy", "pauper"):
            self.assertTrue(any(f"legal:{fmt}" in query for query in queries), fmt)
        self.assertTrue(any(item["order"] == "edhrec" for item in MARKET_UNIVERSE_QUERIES))
        recent = next(item for item in MARKET_UNIVERSE_QUERIES if "$RECENT_RELEASE_CUTOFF" in item["q"])
        sub_dollar = next(item for item in MARKET_UNIVERSE_QUERIES if "usd<1" in item["q"])
        self.assertNotIn("usd>=", recent["q"])
        self.assertEqual(recent["pages"], 8)
        self.assertEqual(sub_dollar["pages"], 5)
        self.assertEqual(MARKET_UNIVERSE_PAGES_PER_QUERY, 4)
        self.assertEqual(RECENT_RELEASE_LOOKBACK_DAYS, 365)
        self.assertEqual(len(queries), 9)


class BatchedPriceHistoryTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine)
        now = datetime(2026, 12, 21, tzinfo=timezone.utc)
        self.session.add_all([
            TrackedPrinting(scryfall_id="printing-a", name="Alpha", active=True, scope="user", created_at=now, last_seen_at=now),
            TrackedPrinting(scryfall_id="printing-b", name="Beta", active=True, scope="market", created_at=now, last_seen_at=now),
        ])
        self.session.flush()
        self.session.add_all([
            PriceObservation(scryfall_id="printing-a", observed_on=date(2026, 12, 19), captured_at=now, market_usd=Decimal("10.00")),
            PriceObservation(scryfall_id="printing-a", observed_on=date(2026, 12, 20), captured_at=now, market_usd=Decimal("11.00")),
            PriceObservation(scryfall_id="printing-b", observed_on=date(2026, 12, 20), captured_at=now, market_usd=Decimal("0"), foil_usd=Decimal("4.50")),
        ])
        self.session.commit()

    def tearDown(self):
        self.session.close()
        self.engine.dispose()

    def test_model_evaluation_uses_market_universe_not_user_only_collection_rows(self):
        captured = {}

        def fake_history(db, printing_ids, cutoff):
            captured.setdefault("printing_ids", printing_ids)
            return {}

        with patch("app.market.load_price_history_by_printing", side_effect=fake_history):
            evaluate_market_model(days=90, limit=200, db=self.session)

        self.assertEqual(captured["printing_ids"], ["printing-b"])

    def test_market_evaluation_can_include_optional_breakout_backtest(self):
        fake_breakout = {
            "candidate_observations": 2,
            "horizons": {
                "7": {"evaluated": 1, "mean_actual_change_pct": 5.0, "positive_return_share_pct": 100.0, "double_return_share_pct": 0.0, "triple_return_share_pct": 0.0, "five_x_return_share_pct": 0.0},
                "30": {"evaluated": 1, "mean_actual_change_pct": 15.0, "positive_return_share_pct": 100.0, "double_return_share_pct": 0.0, "triple_return_share_pct": 0.0, "five_x_return_share_pct": 0.0},
                "90": {"evaluated": 1, "mean_actual_change_pct": 25.0, "positive_return_share_pct": 100.0, "double_return_share_pct": 0.0, "triple_return_share_pct": 0.0, "five_x_return_share_pct": 0.0},
            },
        }
        with patch("app.market.load_price_history_by_printing", return_value={"printing-b": []}), patch(
            "app.market.backtest_price_series", return_value={"evaluated_forecasts": 0}
        ), patch("app.market.backtest_breakout_series", return_value=fake_breakout) as breakout_backtest, patch(
            "app.market.summarize_market_evaluations", return_value={"status": "building"}
        ):
            result = evaluate_market_model(days=183, limit=200, include_breakout_backtest=True, db=self.session)

        breakout_backtest.assert_called_once()
        self.assertEqual(result["breakout_backtest"]["candidate_observations"], 2)
        self.assertEqual(result["breakout_backtest"]["horizons"]["90"]["evaluated"], 1)

    def test_signal_builder_keeps_ninety_day_anchor_and_staleness_buffer(self):
        captured = {}

        def fake_history(db, printing_ids, cutoff):
            captured.setdefault("cutoff", cutoff)
            captured.setdefault("printing_ids", printing_ids)
            return {}

        with patch("app.market.load_price_history_by_printing", side_effect=fake_history), patch(
            "app.market.get_market_research", return_value={"articles": [], "feed_errors": []}
        ), patch("app.market.load_catalyst_category_priors", return_value={}):
            payload = build_market_signals_payload(self.session, days=90)

        today = datetime.now(timezone.utc).date()
        self.assertEqual((today - captured["cutoff"]).days, 97)
        self.assertEqual(captured["printing_ids"], ["printing-b"])
        self.assertEqual(payload["market_universe"], 1)
        self.assertEqual(payload["user_tracked"], 1)
        self.assertEqual(payload["candidate_counts"], {"upside": 0, "downside": 0, "breakout": 0, "breakout_provisional": 0, "premium_collector": 0, "cross_printing_lagging": 0, "buy_the_dip": 0, "sell_on_spike": 0, "premium_spike_exit": 0})
        self.assertEqual(payload["opportunity_groups"]["breakout"], [])
        self.assertEqual(payload["opportunity_groups"]["breakout_provisional"], [])


    def test_recent_cultural_evidence_flows_into_market_breakout_attention_score(self):
        now = datetime.now(timezone.utc)
        self.session.add(CardOracleProfile(
            oracle_id="oracle-beta",
            name="Beta",
            edhrec_rank=500,
            printings_count=2,
            recent_printings_365d=0,
            supply_checked_at=now,
        ))
        self.session.add(CardPrintingProfile(
            scryfall_id="printing-b",
            oracle_id="oracle-beta",
            set_code="tst",
            rarity="rare",
            finishes=["nonfoil"],
            frame_effects=[],
            promo=False,
        ))
        self.session.add_all([
            CardCulturalSignal(
                oracle_id="oracle-beta",
                source="youtube",
                source_item_id="video-1",
                target_key="oracle:oracle-beta",
                source_url="https://example.com/video-1",
                category="fandom",
                headline="Beta card discussion",
                published_at=now - timedelta(days=1),
                observed_at=now,
                engagement_count=150,
                mention_count=12,
                sentiment=Decimal("0.8"),
                evidence_confidence=Decimal("0.9"),
            ),
            CardCulturalSignal(
                oracle_id="oracle-beta",
                source="reddit",
                source_item_id="post-1",
                target_key="oracle:oracle-beta",
                source_url="https://example.com/post-1",
                category="collector_interest",
                headline="Collectors discuss Beta",
                published_at=now - timedelta(days=2),
                observed_at=now,
                engagement_count=100,
                mention_count=8,
                sentiment=Decimal("0.7"),
                evidence_confidence=Decimal("0.8"),
            ),
        ])
        self.session.commit()

        forecast = {
            "status": "forecast",
            "name": "Beta",
            "latest_price": 2.0,
            "change_7d_pct": 20.0,
            "change_30d_pct": 40.0,
            "confidence_pct": 70.0,
            "projected_change_pct": 10.0,
        }
        with patch("app.market.load_price_history_by_printing", return_value={"printing-b": []}), patch(
            "app.market.measure_price_data_quality",
            return_value={
                "price_observation_age_days": 0, "price_observations_7d": 7,
                "price_observations_30d": 20, "price_observation_span_30d_days": 29,
                "price_data_quality_score": 95.0, "price_data_quality_status": "strong",
            },
        ), patch("app.market.evaluate_price_series", return_value=forecast), patch(
            "app.market.apply_news_catalysts"
        ), patch("app.market.classify_market_opportunity"), patch(
            "app.market.select_market_candidates", return_value={"upside": [], "downside": []}
        ), patch("app.market.get_market_research", return_value={"articles": [], "feed_errors": []}), patch(
            "app.market.load_catalyst_category_priors", return_value={}
        ):
            payload = build_market_signals_payload(self.session, days=90)

        provisional = payload["opportunity_groups"]["breakout_provisional"]
        self.assertEqual(len(provisional), 1)
        self.assertEqual(provisional[0]["cultural_evidence_status"], "verified")
        self.assertEqual(provisional[0]["cultural_evidence_count_30d"], 2)
        self.assertGreater(provisional[0]["cultural_attention_score"], 0)
        self.assertEqual(provisional[0]["breakout_demand_status"], "unavailable")
        self.assertEqual(provisional[0]["breakout_attention_status"], "verified")

    def test_groups_ordered_history_for_multiple_printings(self):
        grouped = load_price_history_by_printing(
            self.session,
            ["printing-a", "printing-b"],
            date(2026, 12, 19),
        )
        self.assertEqual([row.market_usd for row in grouped["printing-a"]], [Decimal("10.0000"), Decimal("11.0000")])
        self.assertEqual(len(grouped["printing-b"]), 1)

    def test_failed_sync_transaction_can_still_mark_run_failed(self):
        run = IngestionRun(started_at=datetime(2026, 12, 22, 8, 9, tzinfo=timezone.utc), status="running")
        self.session.add(run)
        self.session.commit()
        run_id = run.id
        self.session.add(IngestionRun(id=run_id, started_at=run.started_at, status="running"))
        with self.assertRaises(IntegrityError):
            self.session.commit()

        _record_market_ingestion_failure(self.session, run_id, RuntimeError("numeric overflow"))
        failed = self.session.get(IngestionRun, run_id)
        self.assertEqual(failed.status, "failed")
        self.assertEqual(failed.error_message, "numeric overflow")

    def test_stale_ingestion_runs_are_marked_interrupted_before_a_new_run(self):
        old_started = datetime(2026, 12, 22, 8, 9, tzinfo=timezone.utc)
        now = datetime(2026, 12, 22, 17, 30, tzinfo=timezone.utc)
        run = IngestionRun(started_at=old_started, status="running")
        self.session.add(run)
        self.session.commit()

        recovered = _interrupt_stale_market_ingestions(self.session, now, stale_minutes=30)
        self.session.refresh(run)
        self.assertEqual(recovered, 1)
        self.assertEqual(run.status, "interrupted")
        self.assertEqual(run.finished_at.replace(tzinfo=timezone.utc), now)
        self.assertIn("Recovered as interrupted", run.error_message)

    def test_coverage_uses_the_same_preferred_finish_as_forecasts(self):
        now = datetime(2026, 12, 21, tzinfo=timezone.utc)
        observations = []
        for day in range(1, 8):
            observations.append(ExternalPriceObservation(
                scryfall_id="printing-a", vendor="tcgplayer", finish="normal",
                price_type="retail", currency="USD", observed_on=date(2026, 12, day),
                raw_price=Decimal("10.00"), provider="cardbase", captured_at=now,
            ))
        for day in range(1, 16):
            observations.append(ExternalPriceObservation(
                scryfall_id="printing-a", vendor="tcgplayer", finish="foil",
                price_type="retail", currency="USD", observed_on=date(2026, 12, day),
                raw_price=Decimal("20.00"), provider="cardbase", captured_at=now,
            ))
        for day in range(1, 4):
            observations.append(ExternalPriceObservation(
                scryfall_id="printing-b", vendor="tcgplayer", finish="normal",
                price_type="retail", currency="USD", observed_on=date(2026, 12, day),
                raw_price=Decimal("5.00"), provider="cardbase", captured_at=now,
            ))
        for day in range(1, 11):
            observations.append(ExternalPriceObservation(
                scryfall_id="printing-b", vendor="tcgplayer", finish="foil",
                price_type="retail", currency="USD", observed_on=date(2026, 12, day),
                raw_price=Decimal("8.00"), provider="cardbase", captured_at=now,
            ))
        self.session.add_all(observations)
        self.session.commit()

        coverage = _market_price_history_coverage(self.session, total=2, today=date(2026, 12, 22))
        self.assertEqual(coverage["30d"]["printings_with_history"], 2)
        self.assertEqual(coverage["30d"]["eligible_price_points"], 10)
        self.assertEqual(coverage["30d"]["printings_meeting_forecast_minimum"], 1)

    def test_mtgjson_history_supersedes_cardbase_for_the_same_printing(self):
        now = datetime(2026, 12, 21, tzinfo=timezone.utc)
        self.session.add_all([
            ExternalPriceObservation(
                scryfall_id="printing-a", vendor="tcgplayer", finish="normal",
                price_type="retail", currency="USD", observed_on=date(2026, 12, 17),
                raw_price=Decimal("1250"), provider="cardbase", captured_at=now,
            ),
            ExternalPriceObservation(
                scryfall_id="printing-a", vendor="tcgplayer", finish="normal",
                price_type="retail", currency="USD", observed_on=date(2026, 12, 18),
                raw_price=Decimal("12.50"), provider="mtgjson", captured_at=now,
            ),
        ])
        self.session.commit()

        grouped = load_price_history_by_printing(
            self.session, ["printing-a"], date(2026, 12, 17)
        )
        dates = [row.observed_on for row in grouped["printing-a"]]
        self.assertNotIn(date(2026, 12, 17), dates)
        self.assertIn(date(2026, 12, 18), dates)
        series = build_canonical_market_series(grouped["printing-a"])
        self.assertEqual(series["finish"], "normal")
        self.assertEqual(series["points"][0]["price"], 12.5)

    def test_history_coverage_prefers_mtgjson_instead_of_mixing_cardbase_units(self):
        now = datetime(2026, 12, 21, tzinfo=timezone.utc)
        rows = [
            ExternalPriceObservation(
                scryfall_id="printing-a", vendor="tcgplayer", finish="normal",
                price_type="retail", currency="USD", observed_on=date(2026, 12, day),
                raw_price=Decimal("1250"), provider="cardbase", captured_at=now,
            )
            for day in range(1, 8)
        ]
        rows.extend([
            ExternalPriceObservation(
                scryfall_id="printing-a", vendor="tcgplayer", finish="normal",
                price_type="retail", currency="USD", observed_on=date(2026, 12, day),
                raw_price=Decimal("12.50"), provider="mtgjson", captured_at=now,
            )
            for day in range(18, 21)
        ])
        self.session.add_all(rows)
        self.session.commit()

        coverage = _market_price_history_coverage(
            self.session, total=1, today=date(2026, 12, 22)
        )
        self.assertEqual(coverage["30d"]["eligible_price_points"], 3)
        self.assertEqual(coverage["30d"]["printings_meeting_forecast_minimum"], 0)

    def test_scryfall_empty_search_is_a_valid_zero_printing_count(self):
        class FakeResponse:
            def __init__(self, status_code, payload=None):
                self.status_code = status_code
                self.payload = payload or {}

            def raise_for_status(self):
                if self.status_code >= 400:
                    raise RuntimeError("unexpected HTTP error")

            def json(self):
                return self.payload

        self.assertEqual(_scryfall_search_total(FakeResponse(404)), 0)
        self.assertEqual(_scryfall_search_total(FakeResponse(200, {"total_cards": 7})), 7)

    def test_history_loader_excludes_unsupported_cardbase_finishes(self):
        now = datetime(2026, 12, 21, tzinfo=timezone.utc)
        self.session.add_all([
            ExternalPriceObservation(
                scryfall_id="printing-a", vendor="tcgplayer", finish="normal",
                price_type="retail", currency="USD", observed_on=date(2026, 12, 20),
                raw_price=Decimal("10.00"), provider="cardbase", captured_at=now,
            ),
            ExternalPriceObservation(
                scryfall_id="printing-a", vendor="tcgplayer", finish="oversized",
                price_type="retail", currency="USD", observed_on=date(2026, 12, 20),
                raw_price=Decimal("99.00"), provider="cardbase", captured_at=now,
            ),
        ])
        self.session.commit()

        executed_sql = []
        def capture_sql(_connection, _cursor, statement, _parameters, _context, _executemany):
            if "external_price_observations" in statement:
                executed_sql.append(statement)

        event.listen(self.engine, "before_cursor_execute", capture_sql)
        try:
            grouped = load_price_history_by_printing(
                self.session, ["printing-a"], date(2026, 12, 20)
            )
        finally:
            event.remove(self.engine, "before_cursor_execute", capture_sql)

        series = build_canonical_market_series(grouped["printing-a"])
        self.assertEqual(series["finish"], "normal")
        # The existing Scryfall value remains authoritative for this date.
        self.assertEqual(series["points"][0]["price"], 11.0)
        self.assertTrue(any("external_price_observations.finish IN" in sql for sql in executed_sql))

    def test_cutoff_excludes_older_observations(self):
        grouped = load_price_history_by_printing(
            self.session,
            ["printing-a", "printing-b"],
            date(2026, 12, 20),
        )
        self.assertEqual(len(grouped["printing-a"]), 1)
        self.assertEqual(grouped["printing-a"][0].observed_on, date(2026, 12, 20))


    def test_cardbase_replaces_zero_scryfall_price_for_same_finish(self):
        observed_on = date(2026, 12, 20)
        captured_at = datetime(2026, 12, 21, 18, tzinfo=timezone.utc)
        self.session.add(ExternalPriceObservation(
            scryfall_id="printing-b",
            vendor="tcgplayer",
            finish="normal",
            price_type="retail",
            currency="USD",
            observed_on=observed_on,
            raw_price=Decimal("6.50"),
            provider="cardbase",
            captured_at=captured_at,
        ))
        # The existing Scryfall row has a zero normal price and a valid foil
        # price. Cardbase should fill normal rather than forcing foil fallback.
        self.session.commit()

        grouped = load_price_history_by_printing(
            self.session, ["printing-b"], observed_on
        )
        series = build_canonical_market_series(grouped["printing-b"])
        self.assertEqual(series["finish"], "normal")
        self.assertEqual(series["points"][0]["price"], 6.5)
        self.assertEqual(series["input_watermark"], captured_at.replace(tzinfo=None).isoformat())

    def test_archived_usd_retail_history_fills_missing_price_dates(self):
        archived = [
            SimpleNamespace(
                scryfall_id="printing-a", vendor="tcgplayer", finish="normal",
                price_type="retail", currency="USD", observed_on=date(2026, 12, 18),
                raw_price=Decimal("9.25"), provider="cardbase",
                captured_at=datetime(2026, 12, 19, tzinfo=timezone.utc),
            ),
            SimpleNamespace(
                scryfall_id="printing-a", vendor="cardmarket", finish="normal",
                price_type="retail", currency="EUR", observed_on=date(2026, 12, 18),
                raw_price=Decimal("8.25"), provider="cardbase",
                captured_at=datetime(2026, 12, 19, tzinfo=timezone.utc),
            ),
        ]
        archive = SimpleNamespace(read_observations=Mock(return_value=archived))
        with patch("app.historical_archive.archive_store_from_env", return_value=archive):
            grouped = load_price_history_by_printing(
                self.session, ["printing-a"], date(2026, 12, 18)
            )
        by_day = {row.observed_on: row for row in grouped["printing-a"]}
        self.assertEqual(by_day[date(2026, 12, 18)].market_usd, Decimal("9.25"))

    def test_empty_printing_list_returns_empty_without_query(self):
        self.assertEqual(load_price_history_by_printing(self.session, [], date(2026, 12, 19)), {})

class CanonicalMarketSeriesTests(unittest.TestCase):
    def test_regular_market_series_does_not_fall_back_to_foil_on_gaps(self):
        history = [
            SimpleNamespace(observed_on=date(2026, 12, 1), market_usd=Decimal("10"), foil_usd=Decimal("20"), etched_usd=None, captured_at=datetime(2026, 12, 1, 12, tzinfo=timezone.utc)),
            SimpleNamespace(observed_on=date(2026, 12, 2), market_usd=None, foil_usd=Decimal("35"), etched_usd=None, captured_at=datetime(2026, 12, 4, 18, tzinfo=timezone.utc)),
            SimpleNamespace(observed_on=date(2026, 12, 3), market_usd=Decimal("12"), foil_usd=None, etched_usd=None, captured_at=datetime(2026, 12, 3, 18, tzinfo=timezone.utc)),
        ]
        result = build_canonical_market_series(history)
        self.assertEqual(result["finish"], "normal")
        self.assertEqual(result["points"], [
            {"date": date(2026, 12, 1), "price": 10.0},
            {"date": date(2026, 12, 3), "price": 12.0},
        ])
        # The later foil-only capture must not become the watermark for the
        # selected normal-market series.
        self.assertEqual(result["input_watermark"], "2026-12-03T18:00:00+00:00")

    def test_selected_finish_watermark_uses_actual_cardbase_capture_time(self):
        history = [
            SimpleNamespace(
                observed_on=date(2026, 12, 1),
                market_usd=Decimal("10"),
                foil_usd=None,
                etched_usd=None,
                captured_at=datetime(2026, 12, 1, 0, tzinfo=timezone.utc),
                _market_usd_captured_at=datetime(2026, 12, 2, 15, tzinfo=timezone.utc),
            ),
        ]
        result = build_canonical_market_series(history)
        self.assertEqual(result["input_watermark"], "2026-12-02T15:00:00+00:00")

    def test_selected_finish_watermark_uses_external_capture_not_placeholder_date(self):
        history = [
            SimpleNamespace(
                observed_on=date(2026, 12, 1),
                market_usd=Decimal("10"),
                foil_usd=None,
                etched_usd=None,
                captured_at=datetime(2026, 12, 1, 0, tzinfo=timezone.utc),
                _market_usd_captured_at=datetime(2026, 12, 2, 15, tzinfo=timezone.utc),
            ),
        ]
        result = build_canonical_market_series(history)
        self.assertEqual(result["input_watermark"], "2026-12-02T15:00:00+00:00")

    def test_zero_or_non_finite_regular_values_do_not_block_foil_fallback(self):
        history = [
            SimpleNamespace(observed_on=date(2026, 12, 1), market_usd=Decimal("0"), foil_usd=Decimal("20"), etched_usd=None),
            SimpleNamespace(observed_on=date(2026, 12, 2), market_usd=Decimal("NaN"), foil_usd=Decimal("21"), etched_usd=None),
        ]
        result = build_canonical_market_series(history)
        self.assertEqual(result["finish"], "foil")
        self.assertEqual([point["price"] for point in result["points"]], [20.0, 21.0])

    def test_foil_is_used_only_when_regular_market_series_is_absent(self):
        history = [
            SimpleNamespace(observed_on=date(2026, 12, 1), market_usd=None, foil_usd=Decimal("20"), etched_usd=None),
            SimpleNamespace(observed_on=date(2026, 12, 2), market_usd=None, foil_usd=Decimal("21"), etched_usd=Decimal("30")),
        ]
        result = build_canonical_market_series(history)
        self.assertEqual(result["finish"], "foil")
        self.assertEqual([point["price"] for point in result["points"]], [20.0, 21.0])

    def test_etched_is_last_resort_and_empty_history_is_explicit(self):
        history = [
            SimpleNamespace(observed_on=date(2026, 12, 1), market_usd=None, foil_usd=None, etched_usd=Decimal("30")),
        ]
        result = build_canonical_market_series(history)
        self.assertEqual(result["finish"], "etched")
        self.assertEqual(result["points"][0]["price"], 30.0)
        self.assertEqual(build_canonical_market_series([]), {"finish": None, "points": [], "input_watermark": None})


class CatalystPriorFinishConsistencyTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine)
        event_time = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
        self.session.add(NewsEvent(
            url_hash="b" * 64,
            url="https://example.com/catalyst",
            source="Example",
            title="Example Card demand story",
            summary="",
            category="commander_demand",
            published_at=event_time,
            first_seen_at=event_time,
            matched_printings=[{"scryfall_id": "printing-a", "name": "Alpha"}],
            match_type="title_mention",
        ))
        self.session.add_all([
            PriceObservation(
                scryfall_id="printing-a", observed_on=date(2026, 12, 2),
                captured_at=datetime(2026, 12, 2, 12, tzinfo=timezone.utc),
                market_usd=Decimal("10"), foil_usd=Decimal("20"),
            ),
            PriceObservation(
                scryfall_id="printing-a", observed_on=date(2026, 12, 9),
                captured_at=datetime(2026, 12, 9, 12, tzinfo=timezone.utc),
                market_usd=None, foil_usd=Decimal("30"),
            ),
        ])
        self.session.commit()

    def tearDown(self):
        self.session.close()
        self.engine.dispose()

    def test_catalyst_priors_do_not_switch_from_normal_to_foil_mid_series(self):
        priors = load_catalyst_category_priors(self.session, min_samples=1)
        # The normal market series has no outcome observation on day seven.
        # The foil value must not be substituted as a fake 200% normal-market move.
        self.assertEqual(priors, {})


class MarketEvaluationAggregationTests(unittest.TestCase):
    def test_model_and_momentum_are_aggregated_on_paired_samples(self):
        evaluations = [
            {
                "evaluated_forecasts": 40, "directional_samples": 25, "directional_correct": 15,
                "up_directional_samples": 15, "up_directional_correct": 10,
                "down_directional_samples": 10, "down_directional_correct": 5,
                "forecast_error_p80_pct": 12.0, "mean_absolute_error_pct": 5.0,
                "zero_change_baseline_mae_pct": 8.0, "momentum_baseline_samples": 39,
                "momentum_baseline_mae_pct": 6.0, "paired_model_mae_vs_momentum_pct": 5.5,
                "momentum_baseline_directional_samples": 20, "momentum_baseline_directional_correct": 12,
                "reliability_status": "candidate_for_monitoring",
            },
            {
                "evaluated_forecasts": 20, "directional_samples": 10, "directional_correct": 6,
                "up_directional_samples": 6, "up_directional_correct": 4,
                "down_directional_samples": 4, "down_directional_correct": 2,
                "forecast_error_p80_pct": 10.0, "mean_absolute_error_pct": 4.0,
                "zero_change_baseline_mae_pct": 7.0, "momentum_baseline_samples": 19,
                "momentum_baseline_mae_pct": 5.0, "paired_model_mae_vs_momentum_pct": 4.5,
                "momentum_baseline_directional_samples": 9, "momentum_baseline_directional_correct": 6,
                "reliability_status": "insufficient_sample",
            },
        ]
        result = summarize_market_evaluations(evaluations, tracked_printings_checked=75)
        self.assertEqual(result["evaluated_forecasts"], 60)
        self.assertEqual(result["momentum_baseline_samples"], 58)
        self.assertEqual(result["mean_absolute_error_pct"], 4.67)
        self.assertEqual(result["momentum_baseline_mae_pct"], 5.67)
        self.assertEqual(result["paired_model_mae_vs_momentum_pct"], 5.17)
        self.assertTrue(result["model_beats_zero_change_baseline"])
        self.assertTrue(result["model_beats_momentum_baseline"])
        self.assertEqual(result["reliability_status"], "candidate_for_monitoring")
        self.assertEqual(result["printings_candidate_for_monitoring"], 1)
        self.assertEqual(result["directional_coverage_pct"], 58.3)

    def test_price_tier_metrics_are_aggregated_with_independent_sample_gates(self):
        tier = {
            "tier": "5_to_20", "evaluated_forecasts": 40, "directional_samples": 25,
            "directional_correct": 15, "momentum_baseline_samples": 39,
            "mean_absolute_error_pct": 5.0, "zero_change_baseline_mae_pct": 8.0,
            "momentum_baseline_mae_pct": 6.0, "paired_model_mae_vs_momentum_pct": 5.5,
            "model_beats_zero_change_baseline": True, "model_beats_momentum_baseline": True,
            "reliability_status": "candidate_for_monitoring",
        }
        result = summarize_market_evaluations([{
            "evaluated_forecasts": 40, "directional_samples": 25, "directional_correct": 15,
            "mean_absolute_error_pct": 5.0, "zero_change_baseline_mae_pct": 8.0,
            "momentum_baseline_samples": 39, "momentum_baseline_mae_pct": 6.0,
            "paired_model_mae_vs_momentum_pct": 5.5, "price_tier_evaluations": [tier],
        }], tracked_printings_checked=1)
        five_to_twenty = next(item for item in result["price_tier_evaluations"] if item["tier"] == "5_to_20")
        self.assertEqual(five_to_twenty["evaluated_forecasts"], 40)
        self.assertEqual(five_to_twenty["reliability_status"], "candidate_for_monitoring")
        under_one = next(item for item in result["price_tier_evaluations"] if item["tier"] == "under_1")
        self.assertEqual(under_one["reliability_status"], "insufficient_sample")

    def test_volatility_regimes_aggregate_with_independent_sample_gates(self):
        regime = {
            "regime": "moderate", "evaluated_forecasts": 40, "directional_samples": 25,
            "directional_correct": 15, "momentum_baseline_samples": 39,
            "mean_absolute_error_pct": 5.0, "zero_change_baseline_mae_pct": 8.0,
            "momentum_baseline_mae_pct": 6.0, "paired_model_mae_vs_momentum_pct": 5.5,
            "model_beats_zero_change_baseline": True, "model_beats_momentum_baseline": True,
            "reliability_status": "candidate_for_monitoring",
        }
        result = summarize_market_evaluations([{
            "evaluated_forecasts": 40, "directional_samples": 25, "directional_correct": 15,
            "mean_absolute_error_pct": 5.0, "zero_change_baseline_mae_pct": 8.0,
            "momentum_baseline_samples": 39, "momentum_baseline_mae_pct": 6.0,
            "paired_model_mae_vs_momentum_pct": 5.5,
            "volatility_regime_evaluations": [regime],
        }], tracked_printings_checked=1)
        moderate = next(item for item in result["volatility_regime_evaluations"] if item["regime"] == "moderate")
        self.assertEqual(moderate["evaluated_forecasts"], 40)
        self.assertEqual(moderate["reliability_status"], "candidate_for_monitoring")
        high = next(item for item in result["volatility_regime_evaluations"] if item["regime"] == "high")
        self.assertEqual(high["reliability_status"], "insufficient_sample")

    def test_empty_evaluation_is_not_reliable(self):
        result = summarize_market_evaluations([], tracked_printings_checked=12)
        self.assertEqual(result["reliability_status"], "insufficient_sample")
        self.assertIsNone(result["model_beats_momentum_baseline"])
        self.assertEqual(result["status"], "collecting_history")


if __name__ == "__main__":
    unittest.main()
