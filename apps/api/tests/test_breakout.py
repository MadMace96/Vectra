import unittest
from datetime import date, timedelta

from app.breakout import apply_cross_printing_relationships, backtest_breakout_series, classify_market_segment, measure_price_data_quality, score_breakout_potential, score_cultural_evidence, select_breakout_candidates, summarize_breakout_backtests


def signal(**overrides):
    value = {
        "status": "forecast", "name": "Example Card", "printing_id": "printing-1",
        "oracle_id": "oracle-1", "latest_price": 2.00, "change_7d_pct": 18.0,
        "change_30d_pct": 35.0, "confidence_pct": 75, "supply_data_fresh": True,
        "recent_printings_365d": 0, "sales_count_30d": 14,
    }
    value.update(overrides)
    return value


class BreakoutScoringTests(unittest.TestCase):
    def test_low_to_mid_price_ordinary_card_can_rank_as_breakout(self):
        result = score_breakout_potential(signal())
        self.assertEqual(result["market_segment"], "ordinary")
        self.assertTrue(result["breakout_eligible"])
        self.assertGreaterEqual(result["breakout_potential_score"], 45)
        self.assertEqual(result["breakout_liquidity_status"], "supported")
        self.assertIn("not a percentage-return forecast", result["breakout_score_note"])
        self.assertEqual(result["breakout_demand_status"], "unavailable")
        self.assertEqual(result["breakout_attention_status"], "unavailable")

    def test_high_price_ordinary_card_is_outside_primary_breakout_band(self):
        result = score_breakout_potential(signal(latest_price=75.0))
        self.assertFalse(result["breakout_eligible"])
        self.assertEqual(result["breakout_tier"], "outside_price_band")

    def test_premium_treatment_is_classified_separately(self):
        premium = signal(printing_frame_effects=["showcase"], collectible_full_art=True, is_serialized=True)
        self.assertEqual(classify_market_segment(premium), "premium_collector")
        groups = select_breakout_candidates([signal(), premium])
        self.assertEqual(len(groups["ordinary"]), 1)
        self.assertEqual(len(groups["premium"]), 1)
        self.assertEqual(len(groups["provisional"]), 0)
        self.assertEqual(groups["premium"][0]["market_segment"], "premium_collector")

    def test_available_foil_option_does_not_make_normal_market_price_premium(self):
        normal = signal(printing_finishes=["nonfoil", "foil"], price_finish="normal")
        foil = signal(printing_finishes=["nonfoil", "foil"], price_finish="foil")
        self.assertEqual(classify_market_segment(normal), "ordinary")
        self.assertEqual(classify_market_segment(foil), "ordinary")

    def test_foil_can_be_premium_below_100_when_peer_price_gap_is_material(self):
        base = signal(printing_id="base", oracle_id="shared", latest_price=0.15, price_finish="normal", price_data_quality_score=90, price_observation_age_days=0)
        foil = signal(printing_id="foil", oracle_id="shared", latest_price=12.00, price_finish="foil", price_data_quality_score=90, price_observation_age_days=0)
        rows = apply_cross_printing_relationships([base, foil])
        by_id = {row["printing_id"]: row for row in rows}
        self.assertEqual(by_id["base"]["market_segment"], "ordinary")
        self.assertEqual(by_id["foil"]["market_segment"], "premium_collector")
        self.assertAlmostEqual(by_id["foil"]["cross_printing_price_gap_usd"], 11.85, places=2)
        self.assertGreater(by_id["foil"]["cross_printing_price_multiple"], 50)

    def test_same_scryfall_printing_can_have_separate_nonfoil_and_foil_markets(self):
        normal = signal(
            printing_id="same-printing", printing_variant_id="same-printing:normal",
            oracle_id="shared", latest_price=0.20, price_finish="normal",
            price_data_quality_score=90, price_observation_age_days=0,
        )
        foil = signal(
            printing_id="same-printing", printing_variant_id="same-printing:foil",
            oracle_id="shared", latest_price=11.00, price_finish="foil",
            price_data_quality_score=90, price_observation_age_days=0,
        )
        rows = apply_cross_printing_relationships([normal, foil])
        self.assertEqual(rows[0]["market_segment"], "ordinary")
        self.assertEqual(rows[1]["market_segment"], "premium_collector")

    def test_small_alternate_printing_price_gap_stays_in_ordinary_market(self):
        base = signal(printing_id="base", oracle_id="shared", latest_price=8.00, price_finish="normal", price_data_quality_score=90, price_observation_age_days=0)
        alternate = signal(printing_id="alternate", oracle_id="shared", latest_price=9.00, price_finish="foil", price_data_quality_score=90, price_observation_age_days=0)
        rows = apply_cross_printing_relationships([base, alternate])
        self.assertTrue(all(row["market_segment"] == "ordinary" for row in rows))

    def test_base_copy_demand_can_surface_a_lagging_foil_without_changing_forecast(self):
        base = signal(
            printing_id="base", oracle_id="shared", latest_price=0.25, price_finish="normal",
            change_7d_pct=25.0, change_30d_pct=42.0, price_data_quality_score=90, price_observation_age_days=0,
        )
        foil = signal(
            printing_id="foil", oracle_id="shared", latest_price=12.00, price_finish="foil",
            change_7d_pct=2.0, change_30d_pct=4.0, price_data_quality_score=90, price_observation_age_days=0,
        )
        rows = apply_cross_printing_relationships([base, foil])
        lagging = next(row for row in rows if row["printing_id"] == "foil")
        self.assertEqual(lagging["market_segment"], "premium_collector")
        self.assertEqual(lagging["cross_printing_lag_status"], "lagging_opportunity")
        self.assertGreater(lagging["cross_printing_lag_score"], 0)
        groups = select_breakout_candidates([base, foil])
        self.assertEqual(len(groups["cross_printing_lagging"]), 1)
        self.assertEqual(groups["cross_printing_lagging"][0]["printing_id"], "foil")

    def test_cross_printing_lag_requires_fresh_price_quality_and_no_anomaly(self):
        base = signal(
            printing_id="base", oracle_id="shared", latest_price=0.25, price_finish="normal",
            change_7d_pct=25.0, change_30d_pct=42.0, price_data_quality_score=90,
        )
        stale_foil = signal(
            printing_id="foil", oracle_id="shared", latest_price=12.00, price_finish="foil",
            change_7d_pct=2.0, price_data_quality_score=40, price_observation_age_days=0,
        )
        rows = apply_cross_printing_relationships([base, stale_foil])
        self.assertEqual(next(row for row in rows if row["printing_id"] == "foil")["cross_printing_lag_status"], "not_confirmed")

    def test_verified_cultural_attention_can_surface_an_early_pre_breakout_watch(self):
        result = score_breakout_potential(signal(
            change_7d_pct=0,
            change_30d_pct=0,
            sales_count_30d=None,
            cultural_attention_score=70,
            cultural_evidence_status="verified",
            supply_data_fresh=True,
            recent_printings_365d=0,
            confidence_pct=60,
        ))
        self.assertFalse(result["breakout_eligible"])
        self.assertTrue(result["breakout_early_attention"])
        self.assertEqual(result["breakout_tier"], "early_attention")
        self.assertIn("price momentum is still developing", result["breakout_reason"])
        groups = select_breakout_candidates([signal(
            change_7d_pct=0,
            change_30d_pct=0,
            sales_count_30d=None,
            cultural_attention_score=70,
            cultural_evidence_status="verified",
            supply_data_fresh=True,
            recent_printings_365d=0,
            confidence_pct=60,
        )])
        self.assertEqual(len(groups["provisional"]), 1)
        self.assertTrue(groups["provisional"][0]["breakout_early_attention"])
        high_reprint_risk = score_breakout_potential(signal(
            change_7d_pct=0, change_30d_pct=0, sales_count_30d=None,
            cultural_attention_score=70, cultural_evidence_status="verified",
            supply_data_fresh=True, recent_printings_365d=0, confidence_pct=60,
            reprint_risk_score=80,
        ))
        self.assertFalse(high_reprint_risk["breakout_early_attention"])

    def test_missing_sales_depth_is_provisional_not_verified(self):
        result = score_breakout_potential(signal(sales_count_30d=None))
        self.assertEqual(result["breakout_liquidity_status"], "unverified")
        self.assertFalse(result["breakout_eligible"])
        self.assertIn("unverified", result["breakout_reason"])
        groups = select_breakout_candidates([signal(sales_count_30d=None)])
        self.assertEqual(len(groups["ordinary"]), 0)
        self.assertEqual(len(groups["provisional"]), 1)

    def test_thin_sales_depth_blocks_promotion(self):
        result = score_breakout_potential(signal(sales_count_30d=2))
        self.assertEqual(result["breakout_liquidity_status"], "thin")
        self.assertFalse(result["breakout_eligible"])
        self.assertIn("Fewer than three sales", result["breakout_reason"])

    def test_one_off_spike_is_not_ranked(self):
        result = score_breakout_potential(signal(price_spike_anomaly=True))
        self.assertFalse(result["breakout_eligible"])
        self.assertIn("anomaly", result["breakout_reason"])

    def test_reprint_risk_reduces_score(self):
        low_risk = score_breakout_potential(signal(reprint_risk_score=5))
        high_risk = score_breakout_potential(signal(reprint_risk_score=90))
        self.assertGreater(low_risk["breakout_potential_score"], high_risk["breakout_potential_score"])

    def test_breakout_backtest_summary_requires_broad_non_overlapping_90d_coverage(self):
        results = [
            {
                "candidate_observations": 4,
                "horizons": {
                    "7": {"evaluated": 2, "mean_actual_change_pct": 10.0, "positive_return_share_pct": 50.0, "double_return_share_pct": 0.0, "triple_return_share_pct": 0.0, "five_x_return_share_pct": 0.0},
                    "30": {"evaluated": 2, "mean_actual_change_pct": 20.0, "positive_return_share_pct": 100.0, "double_return_share_pct": 50.0, "triple_return_share_pct": 0.0, "five_x_return_share_pct": 0.0},
                    "90": {"evaluated": 15, "mean_actual_change_pct": 40.0, "positive_return_share_pct": 80.0, "double_return_share_pct": 20.0, "triple_return_share_pct": 0.0, "five_x_return_share_pct": 0.0},
                },
            },
            {
                "candidate_observations": 3,
                "horizons": {
                    "7": {"evaluated": 1, "mean_actual_change_pct": 40.0, "positive_return_share_pct": 100.0, "double_return_share_pct": 100.0, "triple_return_share_pct": 0.0, "five_x_return_share_pct": 0.0},
                    "30": {"evaluated": 1, "mean_actual_change_pct": -10.0, "positive_return_share_pct": 0.0, "double_return_share_pct": 0.0, "triple_return_share_pct": 0.0, "five_x_return_share_pct": 0.0},
                    "90": {"evaluated": 15, "mean_actual_change_pct": 60.0, "positive_return_share_pct": 60.0, "double_return_share_pct": 40.0, "triple_return_share_pct": 20.0, "five_x_return_share_pct": 10.0},
                },
            },
        ]
        result = summarize_breakout_backtests(results, printings_considered=20)
        self.assertEqual(result["status"], "building")
        self.assertEqual(result["printings_evaluated"], 2)
        self.assertEqual(result["printings_with_90d_outcomes"], 2)
        self.assertEqual(result["candidate_observations"], 7)
        self.assertEqual(result["horizons"]["7"]["evaluated"], 3)
        self.assertAlmostEqual(result["horizons"]["7"]["mean_actual_change_pct"], 20.0)
        self.assertAlmostEqual(result["horizons"]["7"]["positive_return_share_pct"], 66.7)
        self.assertAlmostEqual(result["horizons"]["90"]["five_x_return_share_pct"], 5.0)

        broad_results = [dict(row) for _ in range(10) for row in results]
        broad = summarize_breakout_backtests(broad_results, printings_considered=20)
        self.assertEqual(broad["status"], "evaluated")
        self.assertEqual(broad["printings_with_90d_outcomes"], 20)

    def test_cultural_evidence_scores_recent_fandom_and_collector_attention(self):
        as_of = date(2026, 12, 22)
        evidence = [
            {"source": "youtube", "published_at": as_of - timedelta(days=1), "mention_count": 12, "engagement_count": 250, "sentiment": 0.8, "evidence_confidence": 0.9},
            {"source": "reddit", "published_at": as_of - timedelta(days=2), "mention_count": 8, "engagement_count": 140, "sentiment": 0.6, "evidence_confidence": 0.8},
            {"source": "news", "published_at": as_of - timedelta(days=14), "mention_count": 2, "engagement_count": 10, "sentiment": 0.2, "evidence_confidence": 0.7},
        ]
        result = score_cultural_evidence(evidence, as_of)
        self.assertEqual(result["cultural_evidence_status"], "verified")
        self.assertEqual(result["cultural_source_count_30d"], 3)
        self.assertEqual(result["cultural_mentions_7d"], 20)
        self.assertGreater(result["cultural_attention_score"], 0)
        self.assertGreater(result["cultural_acceleration_pct"], 0)

    def test_no_cultural_evidence_does_not_invent_attention_score(self):
        result = score_cultural_evidence([], date(2026, 12, 22))
        self.assertIsNone(result["cultural_attention_score"])
        self.assertEqual(result["cultural_evidence_status"], "unavailable")

    def test_walk_forward_breakout_backtest_reports_7_30_90_day_realized_returns(self):
        start = date(2026, 1, 1)
        points = []
        for index in range(130):
            if index <= 45:
                price = 1.0 * (1.025 ** index)
            else:
                price = 1.0 * (1.025 ** 45) * (0.985 ** (index - 45))
            points.append({"date": start + timedelta(days=index), "price": price})
        result = backtest_breakout_series("Walk Forward Card", points)
        self.assertIn(result["status"], ("evaluated", "awaiting_outcomes"))
        self.assertGreater(result["candidate_observations"], 0)
        self.assertEqual(set(result["horizons"]), {"7", "30", "90"})
        self.assertGreater(result["horizons"]["7"]["evaluated"], 0)
        sample = next(
            item for item in result["recent_samples"]
            if item["actual_changes"].get("7", 0) < 0
        )
        self.assertLess(sample["actual_changes"]["7"], 0)
        self.assertTrue(all(
            (date.fromisoformat(sample["as_of"]) - date.fromisoformat(previous["as_of"])).days >= 7
            for previous in result["recent_samples"]
            if previous is not sample and "7" in previous["actual_changes"]
            and date.fromisoformat(previous["as_of"]) < date.fromisoformat(sample["as_of"])
        ))

    def test_backtest_cooldowns_prevent_overlapping_horizon_windows(self):
        start = date(2026, 1, 1)
        points = [
            {"date": start + timedelta(days=index), "price": 1.0 * (1.02 ** index)}
            for index in range(200)
        ]
        result = backtest_breakout_series("Steady Momentum Card", points)
        self.assertLessEqual(result["horizons"]["7"]["evaluated"], 25)
        self.assertLessEqual(result["horizons"]["30"]["evaluated"], 6)
        self.assertLessEqual(result["horizons"]["90"]["evaluated"], 2)

    def test_ordinary_breakouts_dedupe_alternate_printings_and_keep_best_scored(self):
        lower_score = signal(printing_id="print-a", oracle_id="same-oracle", change_7d_pct=5.0, change_30d_pct=8.0)
        higher_score = signal(printing_id="print-b", oracle_id="same-oracle", latest_price=4.0, change_7d_pct=22.0, change_30d_pct=40.0)
        separate_card = signal(printing_id="print-c", oracle_id="different-oracle")
        groups = select_breakout_candidates([lower_score, higher_score, separate_card])
        self.assertEqual(len(groups["ordinary"]), 2)
        selected = next(item for item in groups["ordinary"] if item["oracle_id"] == "same-oracle")
        self.assertEqual(selected["printing_id"], "print-b")

    def test_ordinary_card_cannot_appear_in_both_verified_and_provisional_lanes(self):
        verified = signal(printing_id="print-a", oracle_id="same-oracle")
        provisional = signal(
            printing_id="print-b", oracle_id="same-oracle", sales_count_30d=None,
            change_7d_pct=0, change_30d_pct=0, cultural_attention_score=70,
            cultural_evidence_status="verified", confidence_pct=60,
        )
        groups = select_breakout_candidates([provisional, verified])
        appearances = [
            item for lane in ("ordinary", "provisional") for item in groups[lane]
            if item["oracle_id"] == "same-oracle"
        ]
        self.assertEqual(len(appearances), 1)
        self.assertEqual(appearances[0]["printing_id"], "print-a")

    def test_premium_collector_printings_remain_distinct(self):
        first = signal(printing_id="premium-a", oracle_id="same-oracle", is_serialized=True)
        second = signal(printing_id="premium-b", oracle_id="same-oracle", is_serialized=True, latest_price=4.0)
        groups = select_breakout_candidates([first, second])
        self.assertEqual(len(groups["premium"]), 2)


    def test_price_data_quality_rewards_fresh_dense_history(self):
        as_of = date(2026, 12, 22)
        dense = [{"date": as_of - timedelta(days=day), "price": 2.0 + day / 100} for day in range(30)]
        result = measure_price_data_quality(dense, as_of)
        self.assertEqual(result["price_observation_age_days"], 0)
        self.assertEqual(result["price_observations_7d"], 7)
        self.assertEqual(result["price_observations_30d"], 30)
        self.assertEqual(result["price_data_quality_status"], "strong")

    def test_sparse_or_stale_price_history_reduces_breakout_score(self):
        base = signal(sales_count_30d=12)
        strong = score_breakout_potential({**base, "price_data_quality_score": 100, "price_data_quality_status": "strong"})
        weak = score_breakout_potential({**base, "price_data_quality_score": 25, "price_data_quality_status": "limited"})
        self.assertGreater(strong["breakout_potential_score"], weak["breakout_potential_score"])
        self.assertIn("coverage is limited", weak["breakout_reason"])

    def test_price_quality_ignores_future_and_invalid_observations(self):
        as_of = date(2026, 12, 22)
        result = measure_price_data_quality([
            {"date": as_of + timedelta(days=2), "price": 100.0},
            {"date": as_of, "price": 0},
            {"date": as_of - timedelta(days=1), "price": 2.0},
        ], as_of)
        self.assertEqual(result["price_observation_age_days"], 1)
        self.assertEqual(result["price_observations_30d"], 1)


if __name__ == "__main__":
    unittest.main()
