import unittest
from datetime import date, timedelta

from app.signals import detect_price_spike_anomaly, apply_news_catalysts, backtest_price_series, classify_market_opportunity, evaluate_price_series, select_market_candidates


class PriceSignalTests(unittest.TestCase):
    def test_reversal_spike_detector_flags_one_off_upward_and_downward_moves(self):
        start = date(2026, 12, 1)
        upward = [
            {"date": start, "price": 2.0},
            {"date": start + timedelta(days=1), "price": 4.2},
            {"date": start + timedelta(days=2), "price": 3.0},
        ]
        downward = [
            {"date": start, "price": 4.0},
            {"date": start + timedelta(days=1), "price": 1.8},
            {"date": start + timedelta(days=2), "price": 2.9},
        ]
        self.assertTrue(detect_price_spike_anomaly(upward)["detected"])
        self.assertTrue(detect_price_spike_anomaly(downward)["detected"])

    def test_reversal_spike_detector_does_not_flag_persistent_breakout(self):
        start = date(2026, 12, 1)
        points = [
            {"date": start, "price": 2.0},
            {"date": start + timedelta(days=1), "price": 4.2},
            {"date": start + timedelta(days=2), "price": 4.4},
            {"date": start + timedelta(days=3), "price": 4.6},
        ]
        self.assertFalse(detect_price_spike_anomaly(points)["detected"])

    def test_insufficient_history_never_invents_forecast(self):
        today = date(2026, 12, 21)
        points = [{"date": today - timedelta(days=i), "price": 10.0} for i in range(4)][::-1]
        result = evaluate_price_series("Example", points, today)
        self.assertEqual(result["status"], "insufficient_data")
        self.assertNotIn("projected_price", result)

    def test_old_latest_observation_cannot_generate_a_current_forecast(self):
        today = date(2026, 12, 22)
        latest = today - timedelta(days=104)
        points = [
            {"date": latest - timedelta(days=99 - index), "price": 10 + index * 0.05}
            for index in range(100)
        ]
        result = evaluate_price_series("Stale Historical Card", points, today)
        self.assertEqual(result["status"], "insufficient_data")
        self.assertEqual(result["price_freshness_status"], "stale")
        self.assertEqual(result["latest_observation_age_days"], 104)
        self.assertEqual(result["as_of"], latest.isoformat())
        self.assertNotIn("projected_price", result)
        self.assertIn("requires an observation within 7 days", result["reason"])

    def test_recent_market_observation_is_explicitly_marked_fresh(self):
        today = date(2026, 12, 22)
        points = [
            {"date": today - timedelta(days=6 - index), "price": 10 + index * 0.1}
            for index in range(7)
        ]
        result = evaluate_price_series("Fresh Card", points, today)
        self.assertEqual(result["status"], "forecast")
        self.assertEqual(result["latest_observation_age_days"], 0)
        self.assertEqual(result["price_freshness_status"], "fresh")

    def test_stale_gap_is_not_mislabeled_as_a_thirty_day_change(self):
        today = date(2026, 12, 22)
        points = [{"date": today - timedelta(days=91), "price": 8.0}]
        points.extend(
            {"date": today - timedelta(days=7 - index), "price": 10.0 + index * 0.2}
            for index in range(8)
        )
        result = evaluate_price_series("Recent Snapshots With Old Gap", points, today)
        self.assertEqual(result["status"], "forecast")
        self.assertIsNotNone(result["change_7d_pct"])
        self.assertIsNone(result["change_30d_pct"])
        self.assertIsNotNone(result["change_90d_pct"])

    def test_missing_seven_day_anchor_does_not_crash_when_thirty_day_trend_exists(self):
        today = date(2026, 12, 22)
        points = [
            {"date": today - timedelta(days=30), "price": 10.0},
            {"date": today - timedelta(days=25), "price": 10.4},
            {"date": today - timedelta(days=20), "price": 10.8},
            {"date": today - timedelta(days=15), "price": 11.2},
            {"date": today - timedelta(days=12), "price": 11.5},
            {"date": today - timedelta(days=11), "price": 11.6},
            {"date": today, "price": 12.0},
        ]
        result = evaluate_price_series("Sparse Short-Term Anchor", points, today)
        self.assertEqual(result["status"], "forecast")
        self.assertIsNone(result["change_7d_pct"])
        self.assertIsNotNone(result["change_30d_pct"])
        self.assertTrue(any("7-day momentum unavailable" in driver for driver in result["drivers"]))

    def test_ninety_day_trend_is_reported_when_history_supports_it(self):
        today = date(2026, 12, 21)
        points = [
            {"date": today - timedelta(days=99 - i), "price": 10 + i * 0.05}
            for i in range(100)
        ]
        result = evaluate_price_series("Long History Card", points, today)
        self.assertEqual(result["status"], "forecast")
        self.assertIsNotNone(result["change_90d_pct"])
        self.assertGreater(result["change_90d_pct"], 0)

    def test_full_ninety_day_range_reports_high_drawdown_and_position(self):
        today = date(2026, 12, 21)
        points = []
        for index in range(100):
            day = today - timedelta(days=99 - index)
            price = 10 + index * 0.1 if index < 75 else 17.5 - (index - 75) * 0.12
            points.append({"date": day, "price": price})
        result = evaluate_price_series("Pullback Card", points, today)
        self.assertEqual(result["status"], "forecast")
        self.assertIsNotNone(result["price_high_90d"])
        self.assertIsNotNone(result["price_low_90d"])
        self.assertEqual(result["range_observations_90d"], 90)
        self.assertEqual(result["price_range_90d_status"], "complete")
        self.assertLess(result["drawdown_from_90d_high_pct"], 0)
        self.assertGreaterEqual(result["range_position_90d_pct"], 0)
        self.assertLessEqual(result["range_position_90d_pct"], 100)

    def test_sparse_ninety_day_history_does_not_claim_a_reliable_price_range(self):
        today = date(2026, 12, 22)
        points = [
            {"date": today - timedelta(days=90), "price": 9.0},
            {"date": today - timedelta(days=89), "price": 10.0},
        ]
        points.extend(
            {"date": today - timedelta(days=7 - index), "price": 11.0 + index * 0.1}
            for index in range(8)
        )
        result = evaluate_price_series("Sparse Range Card", points, today)
        self.assertEqual(result["status"], "forecast")
        self.assertEqual(result["range_observations_90d"], 9)
        self.assertEqual(result["price_range_90d_status"], "sparse")
        self.assertIsNone(result["price_high_90d"])
        self.assertIsNone(result["drawdown_from_90d_high_pct"])
        self.assertIsNotNone(result["change_90d_pct"])

    def test_old_history_cannot_hide_a_recent_gap_in_the_ninety_day_range(self):
        today = date(2026, 12, 22)
        points = [{"date": today - timedelta(days=200), "price": 5.0}]
        points.extend(
            {"date": today - timedelta(days=29 - index), "price": 10.0 + index * 0.1}
            for index in range(30)
        )
        result = evaluate_price_series("Gapped Range Card", points, today)
        self.assertEqual(result["status"], "forecast")
        self.assertEqual(result["range_observations_90d"], 30)
        self.assertEqual(result["price_range_90d_status"], "partial")
        self.assertIsNone(result["price_high_90d"])
        self.assertIsNone(result["price_low_90d"])
        self.assertIsNone(result["drawdown_from_90d_high_pct"])

    def test_partial_history_does_not_claim_a_full_ninety_day_price_range(self):
        today = date(2026, 12, 21)
        points = [
            {"date": today - timedelta(days=29 - index), "price": 10 + index * 0.1}
            for index in range(30)
        ]
        result = evaluate_price_series("Short Range Card", points, today)
        self.assertEqual(result["status"], "forecast")
        self.assertIsNone(result["price_high_90d"])
        self.assertIsNone(result["price_low_90d"])
        self.assertIsNone(result["drawdown_from_90d_high_pct"])
        self.assertIsNone(result["range_position_90d_pct"])
        self.assertEqual(result["price_range_90d_status"], "partial")

    def test_positive_momentum_produces_upside_watch(self):
        today = date(2026, 12, 21)
        points = [{"date": today - timedelta(days=13-i), "price": 10 + i * 0.4} for i in range(14)]
        result = evaluate_price_series("Rising Card", points, today)
        self.assertEqual(result["status"], "forecast")
        self.assertEqual(result["signal"], "upside_watch")
        self.assertGreater(result["projected_price"], result["latest_price"])

    def test_negative_momentum_produces_downside_watch(self):
        today = date(2026, 12, 21)
        points = [{"date": today - timedelta(days=13-i), "price": 20 - i * 0.6} for i in range(14)]
        result = evaluate_price_series("Falling Card", points, today)
        self.assertEqual(result["signal"], "downside_watch")
        self.assertLess(result["projected_price"], result["latest_price"])


    def test_unban_news_adds_bounded_positive_catalyst(self):
        today = date(2026, 12, 21)
        signal = evaluate_price_series("Griselbrand", [{"date": today - timedelta(days=13-i), "price": 10 + i * 0.1} for i in range(14)], today)
        articles = [{"title": "Griselbrand unbanned in Commander", "summary": "The card is legal again.", "url": "https://example.com/unban", "source": "test", "category": "format_change", "matched_cards": ["Griselbrand"], "match_type": "title_mention", "published_at": today.isoformat()}]
        original_projection = signal["projected_change_pct"]
        adjusted = apply_news_catalysts(signal, articles, "Griselbrand", today)
        self.assertEqual(adjusted["news_catalyst_score"], 2.5)
        self.assertGreater(adjusted["projected_change_pct"], original_projection)
        self.assertEqual(len(adjusted["news_catalysts"]), 1)

    def test_reprint_news_is_negative_and_price_reports_are_neutral(self):
        today = date(2026, 12, 21)
        base = evaluate_price_series("Sol Ring", [{"date": today - timedelta(days=13-i), "price": 10.0} for i in range(14)], today)
        articles = [{"title": "Sol Ring reprinted", "summary": "New supply is coming.", "url": "https://example.com/reprint", "category": "reprint_watch", "matched_cards": ["Sol Ring"], "match_type": "title_mention", "published_at": today.isoformat()}]
        adjusted = apply_news_catalysts(base, articles, "Sol Ring", today)
        self.assertEqual(adjusted["news_catalyst_score"], -2.0)
        self.assertEqual(adjusted["signal"], "neutral")

    def test_news_cannot_adjust_insufficient_history(self):
        today = date(2026, 12, 21)
        base = evaluate_price_series("Example", [{"date": today - timedelta(days=i), "price": 10.0} for i in range(4)], today)
        adjusted = apply_news_catalysts(base, [{"category": "format_change", "title": "Example unbanned", "matched_cards": ["Example"], "match_type": "title_mention"}], "Example", today)
        self.assertEqual(adjusted["status"], "insufficient_data")
        self.assertNotIn("news_catalyst_score", adjusted)


    def test_speculative_ban_or_unban_headline_does_not_create_directional_catalyst(self):
        today = date(2026, 12, 21)
        base = evaluate_price_series("Example Card", [{"date": today - timedelta(days=13-i), "price": 10.0} for i in range(14)], today)
        articles = [{"title": "Could Example Card be unbanned?", "summary": "A possible unban is being discussed.", "url": "https://example.com/speculation", "category": "format_change", "matched_cards": ["Example Card"], "match_type": "title_mention", "published_at": today.isoformat()}]
        adjusted = apply_news_catalysts(base, articles, "Example Card", today)
        self.assertEqual(adjusted["news_catalyst_score"], 0.0)
        self.assertEqual(adjusted["signal"], "neutral")


    def test_walk_forward_backtest_never_uses_future_prices_in_forecast(self):
        start = date(2026, 1, 1)
        points = [{"date": start + timedelta(days=i), "price": 10 + i * 0.2} for i in range(75)]
        result = backtest_price_series("Rising Card", points, horizon_days=30)
        self.assertGreater(result["evaluated_forecasts"], 0)
        self.assertIsNotNone(result["mean_absolute_error_pct"])
        self.assertIsNotNone(result["zero_change_baseline_mae_pct"])
        self.assertIsNotNone(result["momentum_baseline_mae_pct"])
        self.assertIn(result["model_beats_zero_change_baseline"], (True, False))
        self.assertGreater(result["up_directional_samples"], 0)
        self.assertIsNotNone(result["up_directional_accuracy_pct"])
        self.assertIsNotNone(result["forecast_error_p80_pct"])
        self.assertTrue(all(sample["target_date"] > sample["as_of"] for sample in result["recent_samples"]))

    def test_duplicate_daily_prices_choose_latest_capture_independent_of_input_order(self):
        start = date(2026, 1, 1)
        points = [
            {"date": start + timedelta(days=i), "price": 10 + i * 0.2,
             "captured_at": f"2026-01-{i + 1:02d}T12:00:00+00:00", "provider": "scryfall"}
            for i in range(14)
        ]
        duplicate_day = start + timedelta(days=13)
        points.extend([
            {"date": duplicate_day, "price": 99.0, "captured_at": "2026-01-14T10:00:00+00:00", "provider": "scryfall"},
            {"date": duplicate_day, "price": 12.0, "captured_at": "2026-01-14T18:00:00+00:00", "provider": "scryfall"},
        ])
        forward = evaluate_price_series("Duplicate Day", points, duplicate_day)
        reversed_result = evaluate_price_series("Duplicate Day", list(reversed(points)), duplicate_day)
        self.assertEqual(forward["observations"], 14)
        self.assertEqual(forward["latest_price"], 12.0)
        self.assertEqual(forward["projected_change_pct"], reversed_result["projected_change_pct"])
        self.assertEqual(forward["latest_price"], reversed_result["latest_price"])

    def test_flat_series_is_neutral(self):
        today = date(2026, 12, 21)
        points = [{"date": today - timedelta(days=13-i), "price": 10.0} for i in range(14)]
        result = evaluate_price_series("Flat Card", points, today)
        self.assertEqual(result["signal"], "neutral")
        self.assertEqual(result["projected_price"], 10.0)


    def test_catalyst_adjustment_blends_with_prospective_category_history(self):
        today = date(2026, 12, 21)
        base = evaluate_price_series("Sol Ring", [
            {"date": today - timedelta(days=13-i), "price": 10.0} for i in range(14)
        ], today)
        article = {
            "title": "Sol Ring reprinted",
            "summary": "New supply is coming.",
            "url": "https://example.com/reprint-history",
            "category": "reprint_watch",
            "matched_cards": ["Sol Ring"],
            "match_type": "title_mention",
            "published_at": today.isoformat(),
        }
        heuristic_only = apply_news_catalysts(base.copy(), [article], "Sol Ring", today)
        calibrated = apply_news_catalysts(
            base.copy(), [article], "Sol Ring", today,
            {"reprint_watch": {"samples": 12, "average_change_pct": -2.0, "positive_share_pct": 16.7}},
        )
        self.assertGreater(calibrated["news_catalyst_score"], heuristic_only["news_catalyst_score"])
        self.assertIn("history-calibrated", calibrated["news_catalysts"][0]["label"])
        self.assertEqual(calibrated["news_catalysts"][0]["historical_prior"]["samples"], 12)

    def test_walk_forward_price_tiers_use_as_of_price_not_future_price(self):
        start = date(2026, 1, 1)
        points = [
            {"date": start + timedelta(days=i), "price": 0.50 + i * 0.01}
            for i in range(75)
        ]
        result = backtest_price_series("Low Price Card", points, horizon_days=30)
        self.assertTrue(result["price_tier_evaluations"])
        low_tier = next(item for item in result["price_tier_evaluations"] if item["tier"] == "under_1")
        self.assertGreater(low_tier["evaluated_forecasts"], 0)
        self.assertTrue(all(
            sample["as_of_price"] < 1.0
            for sample in result["recent_samples"]
        ))

    def test_walk_forward_volatility_regime_uses_only_as_of_history(self):
        start = date(2026, 1, 1)
        points = [
            {"date": start + timedelta(days=i), "price": 0.50 * (1.01 ** i)}
            for i in range(75)
        ]
        result = backtest_price_series("Steady Low-Vol Card", points, horizon_days=30)
        low_regime = next(item for item in result["volatility_regime_evaluations"] if item["regime"] == "low")
        self.assertGreater(low_regime["evaluated_forecasts"], 0)
        self.assertTrue(all(sample["as_of_volatility_pct"] < 2.0 for sample in result["recent_samples"]))

    def test_walk_forward_requires_bounded_future_horizon(self):
        start = date(2026, 1, 1)
        points = [{"date": start + timedelta(days=i), "price": 10 + i * 0.1} for i in range(7)]
        points.append({"date": start + timedelta(days=44), "price": 15.0})
        result = backtest_price_series("Sparse Card", points, horizon_days=30)
        self.assertEqual(result["evaluated_forecasts"], 0)
        self.assertEqual(result["skipped_no_horizon_data"], 2)
        self.assertEqual(result["horizon_tolerance_days"], 7)
        self.assertEqual(result["reliability_status"], "insufficient_sample")

    def test_walk_forward_compares_model_and_momentum_on_identical_samples(self):
        start = date(2026, 1, 1)
        points = [{"date": start + timedelta(days=i), "price": 10 + i * 0.12} for i in range(100)]
        result = backtest_price_series("Momentum Card", points, horizon_days=30)
        self.assertEqual(result["momentum_baseline_samples"], result["evaluated_forecasts"] - 1)
        self.assertIsNotNone(result["paired_model_mae_vs_momentum_pct"])
        self.assertIsNotNone(result["directional_coverage_pct"])
        self.assertEqual(result["momentum_baseline_name"], "7-day momentum linear carry-forward")
        sample = result["recent_samples"][-1]
        offset = (date.fromisoformat(sample["as_of"]) - start).days
        seven_day_change = (points[offset]["price"] / points[offset - 7]["price"] - 1.0) * 100.0
        self.assertAlmostEqual(sample["momentum_baseline_change_pct"], round(seven_day_change * 30.0 / 7.0, 1))
        self.assertIn(result["model_beats_momentum_baseline"], (True, False))
        self.assertIn(result["reliability_status"], (
            "insufficient_sample", "insufficient_directional_sample",
            "insufficient_baseline_sample", "candidate_for_monitoring", "baseline_not_beaten",
        ))
        self.assertTrue(all(
            sample["actual_horizon_days"] <= 37 for sample in result["recent_samples"]
        ))

    def test_walk_forward_reports_insufficient_sample_instead_of_reliability(self):
        start = date(2026, 1, 1)
        points = [{"date": start + timedelta(days=i), "price": 10 + i * 0.1} for i in range(50)]
        result = backtest_price_series("Short History", points, horizon_days=30)
        self.assertLess(result["evaluated_forecasts"], 30)
        self.assertEqual(result["reliability_status"], "insufficient_sample")

    def test_short_horizon_uses_narrower_tolerance(self):
        start = date(2026, 1, 1)
        points = [{"date": start + timedelta(days=i), "price": 10 + i * 0.05} for i in range(40)]
        result = backtest_price_series("Short Horizon", points, horizon_days=7)
        self.assertEqual(result["horizon_tolerance_days"], 1)
        self.assertTrue(all(sample["actual_horizon_days"] <= 8 for sample in result["recent_samples"]))


class OpportunityClassificationTests(unittest.TestCase):
    def test_downside_is_separated_into_reprint_pressure_and_recovery_watch(self):
        reprint = classify_market_opportunity({
            "status": "forecast", "projected_change_pct": -8, "confidence_pct": 70,
            "change_7d_pct": -5, "change_30d_pct": -12,
            "printings_count": 20, "recent_printings_365d": 3, "supply_data_fresh": True,
        })
        self.assertEqual(reprint["opportunity_direction"], "downside")
        self.assertEqual(reprint["dip_type"], "multiple_recent_printings")

        recovery = classify_market_opportunity({
            "status": "forecast", "projected_change_pct": -6, "confidence_pct": 60,
            "change_7d_pct": -8, "change_30d_pct": 14,
            "latest_price": 25, "edhrec_rank": 400,
            "printings_count": 40, "recent_printings_365d": 1, "supply_data_fresh": True,
            "change_90d_pct": 18, "drawdown_from_90d_high_pct": -18,
            "range_position_90d_pct": 22,
        })
        self.assertEqual(recovery["dip_type"], "high_demand_pullback_watch")
        self.assertIn("positive 30-day and 90-day trends", recovery["dip_explanation"])
        self.assertIn("18.0% below its 90-day high", recovery["dip_explanation"])
        self.assertEqual(recovery["printing_count_tier"], "very_high")
        self.assertEqual(recovery["supply_demand_profile"], "high_interest_premium_many_printings")
        self.assertEqual(recovery["recent_printings_share_pct"], 2.5)
        self.assertIn("not a buy signal", recovery["dip_explanation"])

    def test_sustained_reprint_overhang_requires_persistent_30_and_90_day_weakness(self):
        result = classify_market_opportunity({
            "status": "forecast", "projected_change_pct": -9, "confidence_pct": 70,
            "change_7d_pct": -6, "change_30d_pct": -14, "change_90d_pct": -22,
            "latest_price": 18, "edhrec_rank": 500,
            "printings_count": 35, "recent_printings_365d": 4, "supply_data_fresh": True,
        })
        self.assertEqual(result["dip_type"], "sustained_reprint_overhang_watch")
        self.assertIn("do not reveal print-run size", result["dip_explanation"])

    def test_recent_reprints_without_ninety_day_weakness_are_not_structural_overhang(self):
        result = classify_market_opportunity({
            "status": "forecast", "projected_change_pct": -7, "confidence_pct": 60,
            "change_7d_pct": -5, "change_30d_pct": -8, "change_90d_pct": 12,
            "recent_printings_365d": 4, "supply_data_fresh": True,
        })
        self.assertEqual(result["dip_type"], "multiple_recent_printings")

    def test_negative_month_inside_positive_quarter_is_a_recovery_watch(self):
        result = classify_market_opportunity({
            "status": "forecast", "projected_change_pct": -6, "confidence_pct": 60,
            "change_7d_pct": -5, "change_30d_pct": -7, "change_90d_pct": 15,
            "supply_data_fresh": False,
        })
        self.assertEqual(result["dip_type"], "longer_term_recovery_watch")

    def test_high_demand_pullback_discloses_sparse_price_range_coverage(self):
        result = classify_market_opportunity({
            "status": "forecast", "projected_change_pct": -6, "confidence_pct": 60,
            "change_7d_pct": -8, "change_30d_pct": 14, "change_90d_pct": 18,
            "latest_price": 25, "edhrec_rank": 400,
            "recent_printings_365d": 1, "supply_data_fresh": True,
            "price_range_90d_status": "sparse",
        })
        self.assertEqual(result["dip_type"], "high_demand_pullback_watch")
        self.assertIn("lacks enough observations to assess discount depth", result["dip_explanation"])

    def test_early_rebound_after_negative_quarter_is_not_high_demand_pullback(self):
        result = classify_market_opportunity({
            "status": "forecast", "projected_change_pct": -6, "confidence_pct": 65,
            "change_7d_pct": -4, "change_30d_pct": 9, "change_90d_pct": -13,
            "latest_price": 25, "edhrec_rank": 400,
            "recent_printings_365d": 1, "supply_data_fresh": True,
        })
        self.assertEqual(result["dip_type"], "recovery_attempt_watch")
        self.assertIn("90-day trend remains negative", result["dip_explanation"])

    def test_high_demand_pullback_requires_a_known_positive_ninety_day_trend(self):
        result = classify_market_opportunity({
            "status": "forecast", "projected_change_pct": -6, "confidence_pct": 60,
            "change_7d_pct": -8, "change_30d_pct": 14,
            "latest_price": 25, "edhrec_rank": 400,
            "recent_printings_365d": 1, "supply_data_fresh": True,
        })
        self.assertEqual(result["dip_type"], "short_term_pullback")

    def test_missing_or_stale_supply_never_claims_reprint_pressure(self):
        result = classify_market_opportunity({
            "status": "forecast", "projected_change_pct": -9, "confidence_pct": 55,
            "change_7d_pct": -6, "change_30d_pct": -15,
            "recent_printings_365d": 5, "supply_data_fresh": False,
        })
        self.assertEqual(result["dip_type"], "persistent_downtrend")

    def test_shortlist_is_balanced_capped_and_deduplicated_by_oracle_card(self):
        rows = []
        for index in range(18):
            rows.append({
                "status": "forecast", "printing_id": f"up-print-{index}",
                "oracle_id": f"up-oracle-{index}", "projected_change_pct": 5 + index,
                "confidence_pct": 60,
            })
            rows.append({
                "status": "forecast", "printing_id": f"down-print-{index}",
                "oracle_id": f"down-oracle-{index}", "projected_change_pct": -(5 + index),
                "confidence_pct": 60,
            })
        # A second printing of an already represented Oracle card must not
        # occupy another daily candidate slot.
        rows.append({
            "status": "forecast", "printing_id": "up-print-duplicate",
            "oracle_id": "up-oracle-17", "projected_change_pct": 40,
            "confidence_pct": 40,
        })
        groups = select_market_candidates(rows, per_direction=15)
        self.assertEqual(len(groups["upside"]), 15)
        self.assertEqual(len(groups["downside"]), 15)
        self.assertEqual(len({item["oracle_id"] for item in groups["upside"]}), 15)
        self.assertEqual(len({item["oracle_id"] for item in groups["downside"]}), 15)
        self.assertEqual(groups["upside"][0]["oracle_id"], "up-oracle-17")
        cross_direction = select_market_candidates([
            {"status": "forecast", "printing_id": "same-up", "oracle_id": "same-oracle", "projected_change_pct": 8, "confidence_pct": 60},
            {"status": "forecast", "printing_id": "same-down", "oracle_id": "same-oracle", "projected_change_pct": -20, "confidence_pct": 70},
        ])
        self.assertEqual(len(cross_direction["upside"]), 0)
        self.assertEqual(len(cross_direction["downside"]), 1)

    def test_high_interest_and_high_print_count_can_still_be_low_value(self):
        elvish_like = classify_market_opportunity({
            "status": "forecast", "projected_change_pct": -5, "confidence_pct": 50,
            "latest_price": 1.25, "edhrec_rank": 400,
            "printings_count": 60, "recent_printings_365d": 0,
            "supply_data_fresh": True,
        })
        self.assertEqual(elvish_like["supply_demand_profile"], "high_interest_low_price_many_printings")

    def test_two_to_four_percent_moves_enter_an_explicit_early_watch_tier(self):
        upside = classify_market_opportunity({
            "status": "forecast", "projected_change_pct": 2.8, "confidence_pct": 48,
        })
        downside = classify_market_opportunity({
            "status": "forecast", "projected_change_pct": -3.1, "confidence_pct": 52,
        })
        self.assertEqual(upside["opportunity_direction"], "upside")
        self.assertEqual(upside["forecast_tier"], "early_watch")
        self.assertEqual(upside["signal"], "upside_watch")
        self.assertEqual(upside["directional_watch_threshold_pct"], 2.0)
        self.assertEqual(downside["opportunity_direction"], "downside")
        self.assertEqual(downside["forecast_tier"], "early_watch")
        self.assertEqual(downside["signal"], "downside_watch")

    def test_four_percent_or_larger_moves_keep_the_stronger_forecast_tier(self):
        result = classify_market_opportunity({
            "status": "forecast", "projected_change_pct": 6.0, "confidence_pct": 65,
        })
        self.assertEqual(result["opportunity_direction"], "upside")
        self.assertEqual(result["forecast_tier"], "directional_forecast")

    def test_directional_watch_threshold_is_inclusive_at_two_percent(self):
        boundary = classify_market_opportunity({
            "status": "forecast", "projected_change_pct": 2.0, "confidence_pct": 50,
        })
        below = classify_market_opportunity({
            "status": "forecast", "projected_change_pct": 1.99, "confidence_pct": 50,
        })
        self.assertEqual(boundary["opportunity_direction"], "upside")
        self.assertEqual(boundary["forecast_tier"], "early_watch")
        self.assertEqual(below["opportunity_direction"], "watch")

    def test_neutral_forecast_is_not_promoted_to_candidate(self):
        result = classify_market_opportunity({
            "status": "forecast", "projected_change_pct": 1.2, "confidence_pct": 50,
        })
        self.assertEqual(result["opportunity_direction"], "watch")
        self.assertEqual(result["forecast_tier"], "neutral_watch")
        self.assertIsNone(result["dip_type"])


if __name__ == "__main__":
    unittest.main()
