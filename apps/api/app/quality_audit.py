"""Deterministic, append-only quality checks for every market ingestion and shortlist build.

This module deliberately diagnoses and records decisions; it never changes model
weights or production ranking rules. Any tuning must be separately backtested.
"""
from __future__ import annotations

from collections import Counter
from typing import Any


def build_ingestion_quality_audit(
    *,
    tracked: int,
    updated: int,
    missing: int,
    universe_sync: dict[str, Any] | None,
) -> dict[str, Any]:
    tracked = max(0, int(tracked))
    updated = max(0, int(updated))
    missing = max(0, int(missing))
    coverage = round(updated / tracked * 100, 1) if tracked else 100.0
    findings: list[dict[str, str]] = []
    if tracked and coverage < 70:
        findings.append({"code": "LOW_PRICE_COVERAGE", "severity": "critical", "detail": f"Only {coverage}% of tracked printings received a usable price update."})
    elif tracked and coverage < 90:
        findings.append({"code": "PRICE_COVERAGE_BELOW_TARGET", "severity": "warning", "detail": f"Price update coverage was {coverage}%, below the 90% monitoring target."})
    sync = universe_sync or {}
    errors = sync.get("errors") or []
    if errors:
        findings.append({"code": "UNIVERSE_DISCOVERY_ERRORS", "severity": "warning", "detail": f"{len(errors)} Scryfall discovery page(s) failed; universe refresh was partial."})
    if tracked and missing / tracked > 0.25:
        findings.append({"code": "HIGH_MISSING_PRICE_RATE", "severity": "warning", "detail": f"{round(missing / tracked * 100, 1)}% of tracked printings had no usable price."})
    status = "critical" if any(x["severity"] == "critical" for x in findings) else "warning" if findings else "pass"
    return {
        "audit_version": "ingestion-quality-v1",
        "status": status,
        "score": max(0, min(100, round(coverage - min(25, len(errors) * 2)))),
        "tracked_printings": tracked,
        "updated_printings": updated,
        "missing_prices": missing,
        "price_coverage_pct": coverage,
        "universe_discovery_status": sync.get("status", "unknown"),
        "universe_discovery_errors": len(errors),
        "findings": findings,
        "policy": "Audits collection coverage and discovery completeness. It does not treat missing prices as zero or infer liquidity.",
    }


def build_selection_quality_audit(payload: dict[str, Any], mover_snapshots: dict[str, dict[str, Any]]) -> dict[str, Any]:
    # `signals` is intentionally only the selected forecast shortlist; full-window coverage is separate.
    signals = payload.get("signals") or []
    coverage = payload.get("market_coverage") or {}
    counts = Counter(payload.get("insufficient_data_reasons") or {})
    for item in signals:
        if item.get("latest_price") is None:
            counts["missing_price"] += 1
        if int(item.get("price_observation_age_days") or 0) > 3:
            counts["stale_price"] += 1
        if float(item.get("price_data_quality_score") or 0) < 65:
            counts["below_quality_threshold"] += 1
        if item.get("price_spike_anomaly"):
            counts["price_spike_anomaly"] += 1
        if item.get("status") == "forecast":
            counts["forecast_ready"] += 1
        else:
            counts["not_forecast_ready"] += 1

    lane_specs = (
        ("7d", "gainers", "ordinary"), ("7d", "losers", "ordinary"),
        ("7d", "premium_gainers", "premium"), ("7d", "premium_losers", "premium"),
        ("30d", "gainers", "ordinary"), ("30d", "losers", "ordinary"),
        ("30d", "premium_gainers", "premium"), ("30d", "premium_losers", "premium"),
        ("90d", "gainers", "ordinary"), ("90d", "losers", "ordinary"),
        ("90d", "premium_gainers", "premium"), ("90d", "premium_losers", "premium"),
    )
    lanes: list[dict[str, Any]] = []
    findings: list[dict[str, str]] = []
    for period, key, segment in lane_specs:
        rows = ((payload.get("market_movers") or {}).get(period) or {}).get(key) or []
        oracle_counts = Counter(str(row.get("oracle_id")) for row in rows if row.get("oracle_id"))
        duplicate_oracles = [oracle for oracle, count in oracle_counts.items() if count > 1]
        if duplicate_oracles and segment == "ordinary":
            findings.append({"code": "DUPLICATE_ORACLE_IN_LANE", "severity": "warning", "detail": f"{period} {key} contains {len(duplicate_oracles)} Oracle card identity/identities more than once."})
        candidates = []
        for rank, row in enumerate(rows[:10], start=1):
            candidates.append({
                "rank": rank,
                "name": row.get("name"),
                "printing_id": row.get("printing_id"),
                "oracle_id": row.get("oracle_id"),
                "set_code": row.get("set_code"),
                "price_finish": row.get("price_finish"),
                "latest_price": row.get("latest_price"),
                "start_price": row.get("mover_start_price"),
                "change_pct": row.get("mover_change_pct"),
                "change_usd": row.get("mover_change_usd"),
                "change_7d_pct": row.get("change_7d_pct"),
                "change_30d_pct": row.get("change_30d_pct"),
                "change_90d_pct": row.get("change_90d_pct"),
                "observations_30d": row.get("price_observations_30d"),
                "history_days": row.get("history_days"),
                "price_age_days": row.get("price_observation_age_days"),
                "quality_score": row.get("price_data_quality_score"),
                "spike_anomaly": bool(row.get("price_spike_anomaly")),
                "impact_score": row.get("impact_score"),
                "rank_basis": "percentage change only; descending for gainers and ascending for losers",
                "eligibility_checks": {
                    "fresh_price": int(row.get("price_observation_age_days") or 0) <= 3,
                    "quality_floor": float(row.get("price_data_quality_score") or 0) >= 65,
                    "no_spike_anomaly": not bool(row.get("price_spike_anomaly")),
                    "minimum_observations": int(row.get("price_observations_7d" if period == "7d" else "price_observations_30d") or 0) >= (3 if period == "7d" else 7 if period == "30d" else 15),
                    "minimum_90d_history": period != "90d" or int(row.get("history_days") or 0) >= 80,
                },
            })
        lanes.append({
            "period": period,
            "direction": "gainers" if "gainers" in key else "losers",
            "segment": segment,
            "candidate_count": len(rows),
            "duplicate_oracle_count": len(duplicate_oracles),
            "ranking_rule": "percentage change only; dollar impact is recorded but is not a ranking input",
            "top_candidates": candidates,
        })

    eligible_by_period = coverage.get("market_mover_eligible_by_period") or {}
    analyzed = int(coverage.get("analyzed_printings") or payload.get("tracked") or 0)
    quality_pass = int(coverage.get("printings_passing_quality_floor") or 0)
    fresh_count = int(coverage.get("printings_with_fresh_price") or 0)
    if not analyzed:
        findings.append({"code": "NO_ANALYZED_PRINTINGS", "severity": "warning", "detail": "The current rotating market-analysis window contains no analyzed printings."})
    score = round(quality_pass / analyzed * 100) if analyzed else 0
    if analyzed and score < 65:
        findings.append({"code": "LOW_MARKET_DATA_QUALITY", "severity": "warning", "detail": f"Only {score}% of the current analysis window passes the configured price-quality floor."})
    status = "warning" if findings else "pass"
    return {
        "audit_version": "selection-quality-v1",
        "status": status,
        "data_quality_score": score,
        "analyzed_printings": analyzed,
        "printings_passing_quality_floor": quality_pass,
        "printings_with_fresh_price": fresh_count,
        "eligible_mover_counts_by_period": eligible_by_period,
        "forecast_ready_printings": int(coverage.get("forecast_ready_printings") or 0),
        "insufficient_data_reasons": dict(counts),
        "lanes": lanes,
        "findings": findings,
        "improvement_policy": "Candidate reasons are preserved for review. Ranking changes require matured forward outcomes, matched baselines, adequate sample sizes, and a separate versioned backtest; no automatic production self-modification.",
    }
