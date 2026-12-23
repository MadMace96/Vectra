from app.quality_audit import build_ingestion_quality_audit, build_selection_quality_audit


def test_ingestion_audit_flags_low_coverage_and_partial_universe_sync():
    audit = build_ingestion_quality_audit(
        tracked=100,
        updated=62,
        missing=38,
        universe_sync={"status": "partial", "errors": ["page 2 timed out"]},
    )
    assert audit["status"] == "critical"
    assert audit["price_coverage_pct"] == 62.0
    assert {item["code"] for item in audit["findings"]} == {
        "LOW_PRICE_COVERAGE",
        "UNIVERSE_DISCOVERY_ERRORS",
        "HIGH_MISSING_PRICE_RATE",
    }


def test_ingestion_audit_passes_clean_collection():
    audit = build_ingestion_quality_audit(
        tracked=100,
        updated=96,
        missing=4,
        universe_sync={"status": "completed", "errors": []},
    )
    assert audit["status"] == "pass"
    assert audit["score"] == 96
    assert audit["findings"] == []


def test_selection_audit_preserves_rank_reasons_and_flags_duplicate_oracle_cards():
    payload = {
        "market_coverage": {"analyzed_printings": 2, "printings_passing_quality_floor": 1, "printings_with_fresh_price": 1, "forecast_ready_printings": 1, "market_mover_eligible_by_period": {"7d": 2, "30d": 0, "90d": 0}},
        "signals": [
            {"latest_price": 2.5, "price_observation_age_days": 1, "price_data_quality_score": 90, "price_spike_anomaly": False, "status": "forecast"},
            {"latest_price": 1.0, "price_observation_age_days": 8, "price_data_quality_score": 50, "price_spike_anomaly": True, "status": "insufficient_history"},
        ],
        "market_movers": {
            "7d": {
                "gainers": [
                    {"name": "Card A", "printing_id": "p1", "oracle_id": "o1", "mover_change_pct": 40, "mover_change_usd": 1.0, "latest_price": 3.5, "price_data_quality_score": 90},
                    {"name": "Card A", "printing_id": "p2", "oracle_id": "o1", "mover_change_pct": 35, "mover_change_usd": 0.8, "latest_price": 3.3, "price_data_quality_score": 88},
                ],
                "losers": [],
            }
        },
    }
    audit = build_selection_quality_audit(payload, {})
    assert audit["status"] == "warning"
    assert audit["analyzed_printings"] == 2
    assert audit["data_quality_score"] == 50
    lane = next(item for item in audit["lanes"] if item["period"] == "7d" and item["direction"] == "gainers")
    assert lane["duplicate_oracle_count"] == 1
    assert lane["top_candidates"][0]["rank"] == 1
    assert lane["top_candidates"][0]["change_pct"] == 40


def test_selection_audit_does_not_flag_duplicate_printings_without_oracle_identity():
    payload = {"signals": [], "market_coverage": {"analyzed_printings": 1, "printings_passing_quality_floor": 1}, "market_movers": {"30d": {"gainers": [{"name": "Card B", "printing_id": "p1"}]}}}
    audit = build_selection_quality_audit(payload, {})
    assert audit["status"] == "pass"
    assert audit["lanes"][4]["duplicate_oracle_count"] == 0
