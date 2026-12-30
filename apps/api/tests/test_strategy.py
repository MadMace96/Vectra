import unittest

from app.strategy import score_dip_recovery, score_spike_exit, select_trade_watchlists


def base(**overrides):
    row = {
        "status": "forecast", "name": "Test Card", "printing_id": "p1", "oracle_id": "o1",
        "latest_price": 12.0, "change_7d_pct": -12.0, "change_30d_pct": 8.0,
        "change_90d_pct": 24.0, "drawdown_from_90d_high_pct": -18.0,
        "confidence_pct": 70, "price_data_quality_score": 90,
        "supply_data_fresh": True, "recent_printings_365d": 0, "edhrec_rank": 800,
    }
    row.update(overrides)
    return row


class TradeWatchlistTests(unittest.TestCase):
    def test_recoverable_pullback_qualifies_as_watch_only(self):
        result = score_dip_recovery(base())
        self.assertTrue(result["dip_recovery_eligible"])
        self.assertEqual(result["dip_recovery_status"], "watch_only")
        self.assertGreater(result["dip_recovery_score"], 60)
        self.assertIn("not a buy instruction", result["dip_recovery_reason"])

    def test_persistent_downtrend_and_reprint_overhang_are_excluded(self):
        result = score_dip_recovery(base(change_30d_pct=-12, change_90d_pct=-28, recent_printings_365d=4))
        self.assertFalse(result["dip_recovery_eligible"])

    def test_no_real_pullback_is_not_a_dip_candidate(self):
        result = score_dip_recovery(base(drawdown_from_90d_high_pct=-3))
        self.assertFalse(result["dip_recovery_eligible"])

    def test_spike_exit_requires_rapid_rise_and_excludes_anomaly(self):
        self.assertTrue(score_spike_exit(base(change_7d_pct=24))["spike_exit_eligible"])
        self.assertFalse(score_spike_exit(base(change_7d_pct=24, price_spike_anomaly=True))["spike_exit_eligible"])

    def test_premium_spikes_stay_in_separate_lane(self):
        premium = base(change_7d_pct=25, market_segment="premium_collector", printing_frame_effects=["showcase"], collectible_full_art=True)
        groups = select_trade_watchlists([premium])
        self.assertEqual(len(groups["premium_spike_exit"]), 1)
        self.assertEqual(len(groups["sell_on_spike"]), 0)

    def test_market_wide_deduplication_uses_card_identity(self):
        first = base()
        second = base(printing_id="p2", latest_price=13.0, oracle_id="o1")
        groups = select_trade_watchlists([first, second])
        self.assertEqual(len(groups["buy_the_dip"]), 1)


if __name__ == "__main__":
    unittest.main()
