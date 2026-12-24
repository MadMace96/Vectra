import unittest
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import patch

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.database import Base
from app.market import MARKET_FORECAST_MODEL_VERSION, get_forecast_snapshot_evaluation, get_market_mover_snapshot_evaluation, router, snapshot_market_forecasts, summarize_confidence_reliability
from app.models import ForecastSnapshot, ForecastSnapshotRun, PriceObservation, TrackedPrinting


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


    def test_confidence_reliability_is_diagnostic_and_uses_sample_gates(self):
        samples = (
            [{"score_pct": 80, "direction_correct": index < 18} for index in range(30)]
            + [{"score_pct": 40, "direction_correct": index < 18} for index in range(30)]
            + [{"score_pct": 100, "direction_correct": True}]
        )
        result = summarize_confidence_reliability(samples)
        self.assertEqual(result["status"], "diagnostic_only")
        self.assertFalse(result["calibrated_probability_available"])
        self.assertEqual(result["reliable_bin_count"], 2)
        self.assertEqual(result["expected_absolute_calibration_gap_pct"], 20.0)
        self.assertEqual(result["weighted_signed_calibration_gap_pct"], 0.0)
        self.assertEqual(result["bins"][4]["sample_gate"], "insufficient_sample")

    def test_confidence_reliability_does_not_claim_calibration_without_samples(self):
        result = summarize_confidence_reliability([])
        self.assertEqual(result["status"], "insufficient_sample")
        self.assertIsNone(result["expected_absolute_calibration_gap_pct"])
        self.assertFalse(result["calibrated_probability_available"])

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

    def test_live_snapshot_evaluation_uses_the_original_finish(self):
        started = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
        run = ForecastSnapshotRun(
            snapshot_date=date(2026, 11, 1),
            model_version=MARKET_FORECAST_MODEL_VERSION,
            horizon_days=30,
            started_at=started,
            finished_at=started,
            status="completed",
            tracked_count=2,
            forecast_ready_count=2,
            snapshot_count=2,
            selection_policy="top_50_absolute_projected_change",
        )
        self.db.add(run)
        self.db.flush()
        self.db.add_all([
            ForecastSnapshot(
                run_id=run.id,
                scryfall_id=self.printing_ids[0],
                snapshot_at=started,
                as_of=date(2026, 11, 1),
                price_finish="normal",
                latest_price=Decimal("10"),
                projected_price=Decimal("11.5"),
                projected_change_pct=Decimal("15"),
                price_only_projected_change_pct=Decimal("18"),
                news_catalyst_score=Decimal("1"),
                confidence_pct=60,
                signal="upside_watch",
                feature_snapshot={"change_7d_pct": 3.0},
                forecast_payload={},
            ),
            ForecastSnapshot(
                run_id=run.id,
                scryfall_id=self.printing_ids[1],
                snapshot_at=started,
                as_of=date(2026, 11, 1),
                price_finish="normal",
                latest_price=Decimal("20"),
                projected_price=Decimal("19"),
                projected_change_pct=Decimal("-5"),
                price_only_projected_change_pct=Decimal("-4"),
                news_catalyst_score=Decimal("0"),
                confidence_pct=55,
                signal="downside_watch",
                feature_snapshot={},
                forecast_payload={},
            ),
            PriceObservation(
                scryfall_id=self.printing_ids[0],
                observed_on=date(2026, 12, 1),
                captured_at=datetime(2026, 12, 1, 15, tzinfo=timezone.utc),
                market_usd=Decimal("12"),
                foil_usd=Decimal("100"),
            ),
            PriceObservation(
                scryfall_id=self.printing_ids[1],
                observed_on=date(2026, 12, 1),
                captured_at=datetime(2026, 12, 1, 15, tzinfo=timezone.utc),
                market_usd=None,
                foil_usd=Decimal("30"),
            ),
        ])
        self.db.commit()

        result = get_forecast_snapshot_evaluation(limit_runs=40, db=self.db)
        group = result["groups"][0]
        self.assertEqual(result["status"], "evaluated")
        self.assertEqual(result["snapshots_considered"], 2)
        self.assertEqual(result["evaluated"], 1)
        self.assertEqual(result["awaiting_price_observation"], 1)
        self.assertEqual(group["mean_absolute_error_pct"], 5.0)
        self.assertEqual(group["price_only_mean_absolute_error_pct"], 2.0)
        self.assertEqual(group["zero_change_baseline_mae_pct"], 20.0)
        self.assertEqual(group["model_vs_zero_change_mae_lift_pct"], 15.0)
        self.assertAlmostEqual(group["momentum_baseline_mae_pct"], 7.143, places=3)
        self.assertEqual(group["momentum_sample_count"], 1)
        self.assertAlmostEqual(group["model_vs_momentum_mae_lift_pct"], 2.143, places=3)
        self.assertEqual(group["price_only_vs_zero_change_mae_lift_pct"], 18.0)
        self.assertEqual(group["directional_accuracy_pct"], 100.0)
        self.assertEqual(group["news_overlay_mae_lift_pct"], -3.0)

    def test_live_evaluation_reports_rebound_rates_by_downside_classification(self):
        started = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
        third_id = "00000000-0000-0000-0000-000000000003"
        self.db.add(TrackedPrinting(
            scryfall_id=third_id, name="Snapshot Card 3", active=True,
            created_at=started, last_seen_at=started,
        ))
        run = ForecastSnapshotRun(
            snapshot_date=date(2026, 11, 1),
            model_version=MARKET_FORECAST_MODEL_VERSION,
            horizon_days=30,
            started_at=started,
            finished_at=started,
            status="completed",
            tracked_count=3,
            forecast_ready_count=3,
            snapshot_count=3,
            selection_policy="top_15_upside_and_15_downside_impact_confidence",
        )
        self.db.add(run)
        self.db.flush()
        cases = [
            (self.printing_ids[0], "high_demand_pullback_watch", Decimal("10"), Decimal("12")),
            (self.printing_ids[1], "sustained_reprint_overhang_watch", Decimal("20"), Decimal("18")),
            (third_id, "recovery_attempt_watch", Decimal("15"), Decimal("15.75")),
        ]
        for printing_id, dip_type, snapshot_price, actual_price in cases:
            self.db.add(ForecastSnapshot(
                run_id=run.id, scryfall_id=printing_id, snapshot_at=started,
                as_of=date(2026, 11, 1), price_finish="normal",
                latest_price=snapshot_price, projected_price=snapshot_price * Decimal("0.94"),
                projected_change_pct=Decimal("-6"), price_only_projected_change_pct=Decimal("-5"),
                news_catalyst_score=Decimal("0"), confidence_pct=60,
                signal="downside_watch",
                feature_snapshot={"opportunity_direction": "downside", "dip_type": dip_type},
                forecast_payload={},
            ))
            self.db.add(PriceObservation(
                scryfall_id=printing_id, observed_on=date(2026, 12, 1),
                captured_at=datetime(2026, 12, 1, 15, tzinfo=timezone.utc),
                market_usd=actual_price,
            ))
        self.db.commit()

        result = get_forecast_snapshot_evaluation(limit_runs=40, db=self.db)
        group = result["groups"][0]
        outcomes = {item["dip_type"]: item for item in group["downside_classification_outcomes"]}
        self.assertEqual(result["evaluated"], 3)
        self.assertEqual(outcomes["high_demand_pullback_watch"]["30_day_rebound_rate_pct"], 100.0)
        self.assertEqual(outcomes["high_demand_pullback_watch"]["mean_actual_change_pct"], 20.0)
        self.assertEqual(outcomes["sustained_reprint_overhang_watch"]["30_day_continued_decline_rate_pct"], 100.0)
        self.assertEqual(outcomes["sustained_reprint_overhang_watch"]["mean_actual_change_pct"], -10.0)
        self.assertEqual(outcomes["recovery_attempt_watch"]["evaluated"], 1)
        self.assertEqual(outcomes["high_demand_pullback_watch"]["90_day_awaiting_maturity"], 1)
        self.assertEqual(outcomes["high_demand_pullback_watch"]["90_day_evaluated"], 0)

    def test_live_evaluation_measures_ninety_day_dip_followthrough(self):
        started = datetime(2026, 8, 1, 12, tzinfo=timezone.utc)
        third_id = "00000000-0000-0000-0000-000000000003"
        self.db.add(TrackedPrinting(
            scryfall_id=third_id, name="Snapshot Card 3", active=True,
            created_at=started, last_seen_at=started,
        ))
        run = ForecastSnapshotRun(
            snapshot_date=date(2026, 8, 1),
            model_version=MARKET_FORECAST_MODEL_VERSION,
            horizon_days=30,
            started_at=started,
            finished_at=started,
            status="completed",
            tracked_count=3,
            forecast_ready_count=3,
            snapshot_count=3,
            selection_policy="top_15_upside_and_15_downside_impact_confidence",
        )
        self.db.add(run)
        self.db.flush()
        cases = [
            (self.printing_ids[0], "high_demand_pullback_watch", Decimal("10"), Decimal("11"), Decimal("12")),
            (self.printing_ids[1], "sustained_reprint_overhang_watch", Decimal("20"), Decimal("18"), Decimal("15")),
            (third_id, "recovery_attempt_watch", Decimal("15"), Decimal("15.75"), Decimal("14.25")),
        ]
        for printing_id, dip_type, baseline, actual_30, actual_90 in cases:
            self.db.add(ForecastSnapshot(
                run_id=run.id, scryfall_id=printing_id, snapshot_at=started,
                as_of=date(2026, 8, 1), price_finish="normal",
                latest_price=baseline, projected_price=baseline * Decimal("0.94"),
                projected_change_pct=Decimal("-6"), price_only_projected_change_pct=Decimal("-5"),
                news_catalyst_score=Decimal("0"), confidence_pct=60,
                signal="downside_watch",
                feature_snapshot={"opportunity_direction": "downside", "dip_type": dip_type},
                forecast_payload={},
            ))
            self.db.add_all([
                PriceObservation(
                    scryfall_id=printing_id, observed_on=date(2026, 8, 31),
                    captured_at=datetime(2026, 8, 31, 15, tzinfo=timezone.utc),
                    market_usd=actual_30,
                ),
                PriceObservation(
                    scryfall_id=printing_id, observed_on=date(2026, 10, 30),
                    captured_at=datetime(2026, 10, 30, 15, tzinfo=timezone.utc),
                    market_usd=actual_90,
                ),
            ])
        self.db.commit()

        result = get_forecast_snapshot_evaluation(limit_runs=40, db=self.db)
        outcomes = {item["dip_type"]: item for item in result["groups"][0]["downside_classification_outcomes"]}
        self.assertEqual(result["evaluated"], 3)
        self.assertEqual(outcomes["high_demand_pullback_watch"]["90_day_rebound_rate_pct"], 100.0)
        self.assertEqual(outcomes["high_demand_pullback_watch"]["90_day_mean_actual_change_pct"], 20.0)
        self.assertEqual(outcomes["sustained_reprint_overhang_watch"]["90_day_continued_decline_rate_pct"], 100.0)
        self.assertEqual(outcomes["sustained_reprint_overhang_watch"]["90_day_mean_actual_change_pct"], -25.0)
        self.assertEqual(outcomes["recovery_attempt_watch"]["90_day_continued_decline_rate_pct"], 100.0)

    def test_candidate_rank_bands_measure_realized_move_and_directional_quality(self):
        started = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
        printing_ids = [
            f"00000000-0000-0000-0000-{index:012d}"
            for index in range(10, 20)
        ]
        self.db.add_all([
            TrackedPrinting(
                scryfall_id=printing_id, name=f"Ranked Card {index}", active=True,
                created_at=started, last_seen_at=started,
            )
            for index, printing_id in enumerate(printing_ids)
        ])
        run = ForecastSnapshotRun(
            snapshot_date=date(2026, 11, 1),
            model_version=MARKET_FORECAST_MODEL_VERSION,
            horizon_days=30,
            started_at=started,
            finished_at=started,
            status="completed",
            tracked_count=10,
            forecast_ready_count=10,
            snapshot_count=10,
            selection_policy="top_15_upside_and_15_downside_impact_confidence",
        )
        self.db.add(run)
        self.db.flush()
        for index, printing_id in enumerate(printing_ids):
            self.db.add(ForecastSnapshot(
                run_id=run.id, scryfall_id=printing_id, snapshot_at=started,
                as_of=date(2026, 11, 1), price_finish="normal",
                latest_price=Decimal("10"), projected_price=Decimal("10.8"),
                projected_change_pct=Decimal("8"), price_only_projected_change_pct=Decimal("8"),
                news_catalyst_score=Decimal("0"), confidence_pct=60,
                signal="upside_watch",
                feature_snapshot={
                    "opportunity_direction": "upside",
                    "impact_score": float(6 - index),
                },
                forecast_payload={},
            ))
            actual_price = Decimal("11") if index < 5 else Decimal("10.1")
            self.db.add(PriceObservation(
                scryfall_id=printing_id, observed_on=date(2026, 12, 1),
                captured_at=datetime(2026, 12, 1, 15, tzinfo=timezone.utc),
                market_usd=actual_price,
            ))
        self.db.commit()

        result = get_forecast_snapshot_evaluation(limit_runs=40, db=self.db)
        rank_outcomes = result["groups"][0]["candidate_rank_outcomes"]
        by_band = {
            item["rank_band"]: item for item in rank_outcomes
            if item["direction"] == "upside"
        }
        self.assertEqual(by_band["1-5"]["candidate_count"], 5)
        self.assertEqual(by_band["6-10"]["candidate_count"], 5)
        self.assertEqual(by_band["1-5"]["mean_absolute_actual_move_pct"], 10.0)
        self.assertEqual(by_band["6-10"]["mean_absolute_actual_move_pct"], 1.0)
        self.assertLess(
            by_band["1-5"]["mean_absolute_error_pct"],
            by_band["6-10"]["mean_absolute_error_pct"],
        )

    def test_supply_collection_is_an_authenticated_post_route(self):
        route = next(
            route for route in router.routes
            if route.path == "/api/v1/market/supply/collect" and "POST" in (route.methods or set())
        )
        self.assertTrue(route.dependencies)

    def test_snapshot_collection_is_an_authenticated_post_route(self):
        route = next(
            route for route in router.routes
            if route.path == "/api/v1/market/forecasts/snapshot" and "POST" in (route.methods or set())
        )
        self.assertTrue(route.dependencies)

    def test_empty_daily_snapshot_can_be_rebuilt_after_history_repair(self):
        generated_at = datetime.now(timezone.utc)
        existing = ForecastSnapshotRun(
            snapshot_date=generated_at.date(),
            model_version=MARKET_FORECAST_MODEL_VERSION,
            horizon_days=30,
            started_at=generated_at,
            finished_at=generated_at,
            status="completed",
            tracked_count=2,
            forecast_ready_count=0,
            snapshot_count=0,
            selection_policy="top_15_upside_and_15_downside_impact_confidence",
        )
        self.db.add(existing)
        self.db.commit()
        payload = {
            "tracked": 2,
            "forecast_ready": 2,
            "signals": [
                self.forecast(self.printing_ids[0], "2026-12-22T15:30:00+00:00", 12.5),
                self.forecast(self.printing_ids[1], "2026-12-22T16:00:00+00:00", -8.0),
            ],
        }
        with patch("app.market.build_market_signals_payload", return_value=payload) as build:
            rebuilt = snapshot_market_forecasts(self.db, rebuild_empty=True)
            repeated = snapshot_market_forecasts(self.db, rebuild_empty=True)

        build.assert_called_once_with(self.db, limit=15, days=90)
        self.assertEqual(rebuilt["status"], "rebuilt_empty")
        self.assertEqual(rebuilt["run_id"], existing.id)
        self.assertEqual(rebuilt["snapshots_saved"], 2)
        self.assertEqual(repeated["status"], "already_exists")
        run = self.db.get(ForecastSnapshotRun, existing.id)
        self.assertEqual(run.forecast_ready_count, 2)
        self.assertEqual(run.snapshot_count, 2)
        self.assertEqual(
            self.db.scalar(select(func.count()).select_from(ForecastSnapshot).where(ForecastSnapshot.run_id == existing.id)),
            2,
        )

    def test_populated_daily_snapshot_can_append_only_new_candidates(self):
        # Snapshot creation keys off the current UTC day; keep the fixture aligned
        # with the runner date so this test remains valid across midnight UTC.
        started = datetime.now(timezone.utc)
        existing = ForecastSnapshotRun(
            snapshot_date=started.date(),
            model_version=MARKET_FORECAST_MODEL_VERSION,
            horizon_days=30,
            started_at=started,
            finished_at=started,
            status="completed",
            tracked_count=2,
            forecast_ready_count=1,
            snapshot_count=1,
            selection_policy="top_15_upside_and_15_downside_impact_confidence",
        )
        self.db.add(existing)
        self.db.flush()
        original_payload = {"original_prediction": True}
        self.db.add(ForecastSnapshot(
            run_id=existing.id,
            scryfall_id=self.printing_ids[0],
            snapshot_at=started,
            as_of=started.date(),
            price_finish="normal",
            latest_price=Decimal("10"),
            projected_price=Decimal("11"),
            projected_change_pct=Decimal("10"),
            confidence_pct=60,
            signal="upside_watch",
            feature_snapshot={},
            forecast_payload=original_payload,
        ))
        self.db.commit()

        payload = {
            "tracked": 2,
            "forecast_ready": 2,
            "signals": [
                self.forecast(self.printing_ids[0], "2026-12-22T15:30:00+00:00", 12.5),
                self.forecast(self.printing_ids[1], "2026-12-22T16:00:00+00:00", -8.0),
            ],
        }
        with patch("app.market.build_market_signals_payload", return_value=payload) as build:
            appended = snapshot_market_forecasts(self.db, append_missing=True)

        build.assert_called_once_with(self.db, limit=15, days=90)
        self.assertEqual(appended["status"], "appended")
        self.assertEqual(appended["snapshots_saved"], 2)
        self.assertEqual(appended["snapshots_added"], 1)
        self.assertEqual(
            self.db.scalar(select(func.count()).select_from(ForecastSnapshot).where(ForecastSnapshot.run_id == existing.id)),
            2,
        )
        original = self.db.scalar(select(ForecastSnapshot).where(
            ForecastSnapshot.run_id == existing.id,
            ForecastSnapshot.scryfall_id == self.printing_ids[0],
        ))
        self.assertEqual(original.forecast_payload, original_payload)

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
            repeated_with_rebuild = snapshot_market_forecasts(self.db, rebuild_empty=True)

        build.assert_called_once_with(self.db, limit=15, days=90)
        self.assertEqual(created["status"], "created")
        self.assertEqual(created["snapshots_saved"], 2)
        self.assertEqual(created["model_version"], MARKET_FORECAST_MODEL_VERSION)
        self.assertEqual(repeated["status"], "already_exists")
        self.assertEqual(repeated["run_id"], created["run_id"])
        self.assertEqual(repeated_with_rebuild["status"], "already_exists")

        run = self.db.get(ForecastSnapshotRun, created["run_id"])
        snapshots = list(self.db.scalars(
            select(ForecastSnapshot).where(ForecastSnapshot.run_id == run.id)
        ).all())
        self.assertEqual(run.status, "completed")
        self.assertEqual(run.tracked_count, 2)
        self.assertEqual(run.forecast_ready_count, 2)
        self.assertEqual(run.snapshot_count, 2)
        self.assertEqual(run.selection_policy, "forecast_shortlist_plus_7_30_90d_market_movers")
        self.assertEqual(run.source_watermark.replace(tzinfo=timezone.utc), datetime(2026, 12, 22, 16, tzinfo=timezone.utc))
        self.assertEqual(len(snapshots), 2)
        self.assertEqual(snapshots[0].price_finish, "normal")
        self.assertEqual(snapshots[0].latest_price, Decimal("10.0000"))
        self.assertEqual(snapshots[0].feature_snapshot["change_7d_pct"], 5.0)
        self.assertEqual(snapshots[0].forecast_payload["news_catalysts"][0]["title"], "Example demand story")


    def test_daily_snapshot_captures_mover_membership_without_treating_it_as_a_forecast(self):
        forecast = self.forecast(self.printing_ids[0], "2026-12-22T16:00:00+00:00", 12.5)
        mover = {
            "printing_id": self.printing_ids[1],
            "name": "Mover Only Card",
            "as_of": "2026-12-22",
            "price_finish": "normal",
            "input_watermark": "2026-12-22T16:00:00+00:00",
            "latest_price": 2.0,
            "mover_change_pct": 35.0,
            "mover_change_usd": 0.5,
            "mover_start_price": 1.5,
        }
        payload = {
            "tracked": 2,
            "forecast_ready": 1,
            "signals": [forecast],
            "market_movers": {
                "7d": {
                    "gainers": [forecast | {"mover_change_pct": 20.0, "mover_change_usd": 2.0, "mover_start_price": 10.0}],
                    "losers": [],
                    "premium_gainers": [],
                    "premium_losers": [],
                },
                "30d": {"gainers": [], "losers": [], "premium_gainers": [], "premium_losers": []},
                "90d": {"gainers": [], "losers": [], "premium_gainers": [], "premium_losers": []},
            },
        }
        payload["market_movers"]["7d"]["gainers"].append(mover)

        with patch("app.market.build_market_signals_payload", return_value=payload):
            result = snapshot_market_forecasts(self.db)

        snapshots = list(self.db.scalars(
            select(ForecastSnapshot).where(ForecastSnapshot.run_id == result["run_id"])
        ).all())
        by_id = {snapshot.scryfall_id: snapshot for snapshot in snapshots}

        self.assertEqual(result["forecast_snapshots_added"], 1)
        self.assertEqual(result["market_mover_printings_added"], 2)
        self.assertEqual(len(snapshots), 2)
        self.assertEqual(by_id[self.printing_ids[0]].feature_snapshot["snapshot_kind"], "forecast")
        self.assertEqual(by_id[self.printing_ids[0]].feature_snapshot["market_mover_entries"][0]["rank"], 1)
        self.assertEqual(by_id[self.printing_ids[1]].feature_snapshot["snapshot_kind"], "market_mover")
        self.assertEqual(by_id[self.printing_ids[1]].signal, "market_mover")
        self.assertEqual(by_id[self.printing_ids[1]].projected_change_pct, Decimal("0.000"))

    def test_market_mover_forward_evaluation_uses_future_same_finish_price(self):
        snapshot_date = date(2026, 12, 10)
        captured_at = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
        run = ForecastSnapshotRun(
            snapshot_date=snapshot_date,
            model_version=MARKET_FORECAST_MODEL_VERSION,
            horizon_days=30,
            started_at=captured_at,
            finished_at=captured_at,
            status="completed",
            tracked_count=1,
            forecast_ready_count=0,
            snapshot_count=1,
            selection_policy="forecast_shortlist_plus_7_30_90d_market_movers",
        )
        self.db.add(run)
        self.db.flush()
        self.db.add(ForecastSnapshot(
            run_id=run.id,
            scryfall_id=self.printing_ids[0],
            snapshot_at=captured_at,
            as_of=snapshot_date,
            price_finish="normal",
            latest_price=Decimal("10"),
            projected_price=Decimal("10"),
            projected_change_pct=Decimal("0"),
            confidence_pct=0,
            signal="market_mover",
            feature_snapshot={
                "snapshot_kind": "market_mover",
                "market_mover_entries": [{
                    "period_days": 7,
                    "segment": "ordinary",
                    "direction": "gainers",
                    "rank": 1,
                    "change_pct": 30.0,
                    "change_usd": 2.0,
                    "start_price": 8.0,
                }],
            },
            forecast_payload={},
        ))
        self.db.add(PriceObservation(
            scryfall_id=self.printing_ids[0],
            observed_on=date(2026, 12, 17),
            captured_at=datetime(2026, 12, 17, 12, tzinfo=timezone.utc),
            market_usd=Decimal("11"),
            foil_usd=Decimal("99"),
        ))
        self.db.commit()

        with patch("app.market.utc_now", return_value=datetime(2026, 12, 23, 12, tzinfo=timezone.utc)):
            result = get_market_mover_snapshot_evaluation(limit_runs=90, db=self.db)

        self.assertEqual(result["status"], "evaluated")
        self.assertEqual(result["candidate_observations"], 1)
        self.assertEqual(result["evaluated"], 1)
        group = result["groups"][0]
        self.assertEqual(group["follow_through_rate_pct"], 100.0)
        self.assertEqual(group["mean_actual_change_pct"], 10.0)
        self.assertEqual(group["rank_outcomes"][0]["rank_band"], "1-5")


    def test_market_mover_only_snapshots_are_excluded_from_forecast_accuracy(self):
        snapshot_date = date(2026, 10, 1)
        captured_at = datetime(2026, 10, 1, 12, tzinfo=timezone.utc)
        run = ForecastSnapshotRun(
            snapshot_date=snapshot_date,
            model_version=MARKET_FORECAST_MODEL_VERSION,
            horizon_days=30,
            started_at=captured_at,
            finished_at=captured_at,
            status="completed",
            tracked_count=1,
            forecast_ready_count=0,
            snapshot_count=1,
            selection_policy="forecast_shortlist_plus_7_30_90d_market_movers",
        )
        self.db.add(run)
        self.db.flush()
        self.db.add(ForecastSnapshot(
            run_id=run.id,
            scryfall_id=self.printing_ids[0],
            snapshot_at=captured_at,
            as_of=snapshot_date,
            price_finish="normal",
            latest_price=Decimal("10"),
            projected_price=Decimal("10"),
            projected_change_pct=Decimal("0"),
            confidence_pct=0,
            signal="market_mover",
            feature_snapshot={"snapshot_kind": "market_mover", "market_mover_entries": []},
            forecast_payload={},
        ))
        self.db.commit()

        with patch("app.market.utc_now", return_value=datetime(2026, 12, 23, 12, tzinfo=timezone.utc)):
            result = get_forecast_snapshot_evaluation(limit_runs=90, db=self.db)

        self.assertEqual(result["status"], "warming_up")
        self.assertEqual(result["snapshots_considered"], 0)
        self.assertEqual(result["evaluated"], 0)


if __name__ == "__main__":
    unittest.main()
