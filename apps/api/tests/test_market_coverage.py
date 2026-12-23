from datetime import date, timedelta

from app.market import market_analysis_window, summarize_market_coverage


def test_market_coverage_reports_universe_gap_and_daily_refresh_behavior():
    signals = [
        {
            "latest_price": 2.5,
            "price_observation_age_days": 0,
            "price_data_quality_score": 90,
            "price_spike_anomaly": False,
            "price_observations_7d": 7,
            "price_observations_30d": 30,
            "history_days": 90,
            "change_7d_pct": 12.0,
            "change_30d_pct": 28.0,
            "change_90d_pct": 45.0,
        },
        {
            "latest_price": None,
            "price_observation_age_days": None,
            "price_data_quality_score": 0,
            "price_spike_anomaly": False,
        },
    ]
    forecasts = [signals[0]]

    result = summarize_market_coverage(10, signals, forecasts)

    assert result["total_active_market_printings"] == 10
    assert result["analyzed_printings"] == 2
    assert result["not_yet_analyzed_printings"] == 8
    assert result["universe_coverage_pct"] == 20.0
    assert result["printings_with_price_history"] == 1
    assert result["printings_with_fresh_price"] == 1
    assert result["forecast_ready_printings"] == 1
    assert result["market_mover_eligible_by_period"] == {"7d": 1, "30d": 1, "90d": 1}
    assert result["price_observation_granularity"] == "daily"
    assert "does not create 24 independent daily observations" in result["hourly_refresh_explanation"]


def test_market_coverage_handles_empty_universe_and_rejects_low_quality_movers():
    low_quality = {
        "latest_price": 3.0,
        "price_observation_age_days": 0,
        "price_data_quality_score": 40,
        "price_spike_anomaly": False,
        "price_observations_7d": 7,
        "price_observations_30d": 30,
        "history_days": 90,
        "change_7d_pct": 100.0,
        "change_30d_pct": 100.0,
        "change_90d_pct": 100.0,
    }

    empty = summarize_market_coverage(0, [], [])
    assert empty["universe_coverage_pct"] == 100.0
    assert empty["not_yet_analyzed_printings"] == 0

    result = summarize_market_coverage(1, [low_quality], [low_quality])
    assert result["printings_passing_quality_floor"] == 0
    assert result["market_mover_eligible_by_period"] == {"7d": 0, "30d": 0, "90d": 0}



def test_market_analysis_windows_rotate_without_gaps_or_overlap():
    total = 6500
    start = date(2026, 12, 24)
    windows = [
        market_analysis_window(total, start + timedelta(days=offset))
        for offset in range(4)
    ]

    assert [item["offset"] for item in windows] == [0, 2000, 4000, 6000]
    assert [item["window_printings"] for item in windows] == [2000, 2000, 2000, 500]
    assert all(item["window_count"] == 4 for item in windows)
    assert [item["window_index"] for item in windows] == [0, 1, 2, 3]


def test_market_analysis_window_handles_empty_and_invalid_page_size():
    empty = market_analysis_window(0, date(2026, 12, 23))
    assert empty == {
        "window_size": 2000,
        "window_count": 1,
        "window_index": 0,
        "offset": 0,
        "window_printings": 0,
    }

    one = market_analysis_window(25, date(2026, 12, 23), page_size=0)
    assert one["window_size"] == 1
    assert one["window_count"] == 25
    assert one["window_printings"] == 1
