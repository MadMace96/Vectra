from app.market import collect_market_mover_snapshot_entries, market_mover_follow_through


def test_market_mover_snapshot_entries_preserve_period_segment_direction_and_rank():
    movers = {
        "7d": {
            "gainers": [
                {"printing_id": "ordinary-a", "mover_change_pct": 42.0, "mover_change_usd": 1.2, "mover_start_price": 2.0},
                {"printing_id": "ordinary-b", "mover_change_pct": 31.0, "mover_change_usd": 0.8, "mover_start_price": 1.5},
            ],
            "losers": [{"printing_id": "ordinary-c", "mover_change_pct": -25.0, "mover_change_usd": -0.5, "mover_start_price": 2.0}],
            "premium_gainers": [{"printing_id": "premium-a", "mover_change_pct": 18.0, "mover_change_usd": 90.0, "mover_start_price": 500.0}],
            "premium_losers": [],
        },
        "30d": {
            "gainers": [],
            "losers": [{"printing_id": "ordinary-a", "mover_change_pct": -12.0, "mover_change_usd": -0.4, "mover_start_price": 3.3}],
            "premium_gainers": [],
            "premium_losers": [],
        },
    }

    result = collect_market_mover_snapshot_entries(movers)

    assert result["ordinary-a"]["entries"] == [
        {
            "period_days": 7,
            "segment": "ordinary",
            "direction": "gainers",
            "rank": 1,
            "change_pct": 42.0,
            "change_usd": 1.2,
            "start_price": 2.0,
        },
        {
            "period_days": 30,
            "segment": "ordinary",
            "direction": "losers",
            "rank": 1,
            "change_pct": -12.0,
            "change_usd": -0.4,
            "start_price": 3.3,
        },
    ]
    assert result["ordinary-b"]["entries"][0]["rank"] == 2
    assert result["premium-a"]["entries"][0]["segment"] == "premium"
    assert result["ordinary-c"]["entries"][0]["direction"] == "losers"


def test_market_mover_follow_through_means_same_direction_as_original_move():
    assert market_mover_follow_through("gainers", 8.5)
    assert not market_mover_follow_through("gainers", -2.0)
    assert market_mover_follow_through("losers", -8.5)
    assert not market_mover_follow_through("losers", 2.0)
    assert not market_mover_follow_through("gainers", 0.0)
