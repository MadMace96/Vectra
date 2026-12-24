"""Format-aware adoption evidence and prospective adoption-to-price evaluation.

Commander and competitive formats are independent demand cohorts. Competitive
snapshots must be comparable only within the same format, source, and cohort.
Adoption lives at Oracle identity; returns are measured on exact printings.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from statistics import mean, median
from typing import Any

SUPPORTED_FORMATS = {"commander", "standard", "pioneer", "modern", "legacy", "pauper"}


def _day(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def summarize_format_adoption(
    snapshots: list[dict[str, Any]], as_of: date | datetime | None = None
) -> dict[str, Any]:
    """Return latest format-specific inclusion and 7/30-day change per source cohort."""
    today = as_of.date() if isinstance(as_of, datetime) else as_of or date.today()
    grouped: dict[str, dict[tuple[str, str], dict[date, dict[str, Any]]]] = defaultdict(
        lambda: defaultdict(dict)
    )
    for row in snapshots:
        fmt = str(row.get("format") or "").strip().lower()
        day = _day(row.get("observed_at"))
        try:
            count = int(row.get("deck_count"))
            denominator = int(row.get("sampled_decks"))
        except (TypeError, ValueError, OverflowError):
            continue
        if fmt not in SUPPORTED_FORMATS or day is None or day > today:
            continue
        if denominator <= 0 or count < 0 or count > denominator:
            continue
        cohort = str(row.get("sample_cohort_hash") or "")
        source = str(row.get("source") or "")
        if not cohort or not source:
            continue
        grouped[fmt][(source, cohort)][day] = {
            "deck_count": count,
            "sampled_decks": denominator,
            "inclusion_pct": count / denominator * 100,
            "cohort": cohort,
            "source": source,
        }

    result: dict[str, Any] = {}
    for fmt, cohort_groups in grouped.items():
        # Keep each source/cohort as an independent time series. Select the
        # freshest comparable series; never let same-day rows overwrite one
        # another or splice different providers together.
        source_cohort, by_day = max(
            cohort_groups.items(),
            key=lambda item: (max(item[1]), len(item[1]), item[0][0], item[0][1]),
        )
        ordered = sorted(by_day.items())
        latest_day, latest = ordered[-1]

        def prior(target: int, low: int, high: int) -> dict[str, Any] | None:
            eligible = [
                (day, item) for day, item in ordered[:-1]
                if low <= (latest_day - day).days <= high
            ]
            return min(eligible, key=lambda pair: abs((latest_day - pair[0]).days - target))[1] if eligible else None

        def change(old: dict[str, Any] | None) -> float | None:
            if old is None or old["inclusion_pct"] <= 0:
                return None
            return round((latest["inclusion_pct"] / old["inclusion_pct"] - 1) * 100, 2)

        p7, p30 = prior(7, 4, 10), prior(30, 25, 35)
        result[fmt] = {
            "observed_at": latest_day.isoformat(),
            "deck_count": latest["deck_count"],
            "sampled_decks": latest["sampled_decks"],
            "inclusion_pct": round(latest["inclusion_pct"], 4),
            "change_7d_pct": change(p7),
            "change_30d_pct": change(p30),
            "snapshot_count": len(ordered),
            "source": source_cohort[0],
            "sample_cohort_hash": source_cohort[1],
            "status": "trend_available" if p7 is not None else "baseline_only",
        }
    return result

def backtest_adoption_lead(
    adoption_snapshots: list[dict[str, Any]],
    printing_prices: dict[str, list[dict[str, Any]]],
    horizons: tuple[int, ...] = (7, 30, 60),
    minimum_adoption_change_pct: float = 10.0,
    minimum_adoption_change_pp: float = 0.5,
) -> dict[str, Any]:
    """Test whether adoption acceleration precedes returns on exact ordinary printings.

    Each adoption row must include oracle_id, format, observed_at, inclusion_pct,
    previous_inclusion_pct, sample_cohort_hash, previous_sample_cohort_hash.
    The two cohort hashes must match. Prices are keyed by exact
    scryfall_id and contain dated price observations. Future prices are outcomes
    only; no future price is read as an input feature.
    """
    matched_outcomes: dict[str, list[float]] = {f"{h}d": [] for h in horizons}
    baseline: dict[str, list[float]] = {f"{h}d": [] for h in horizons}
    by_format_outcomes: dict[str, dict[str, list[float]]] = defaultdict(lambda: {f"{h}d": [] for h in horizons})
    by_format_baseline: dict[str, dict[str, list[float]]] = defaultdict(lambda: {f"{h}d": [] for h in horizons})
    eligible = 0
    excluded_collector = 0
    for signal in adoption_snapshots:
        day = _day(signal.get("observed_at"))
        fmt = str(signal.get("format") or "").lower()
        if day is None or day > date.today() or fmt not in SUPPORTED_FORMATS:
            continue
        try:
            current = float(signal["inclusion_pct"])
            previous = float(signal["previous_inclusion_pct"])
            if current < 0 or previous < 0:
                continue
            delta = (current / previous - 1) * 100 if previous > 0 else None
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            continue
        if (delta is not None and delta < minimum_adoption_change_pct) or (
            delta is None and current < minimum_adoption_change_pp
        ):
            continue
        # A change is comparable only when both observations used the same
        # source cohort. Missing provenance is not silently treated as a match.
        current_cohort = str(signal.get("sample_cohort_hash") or "")
        previous_cohort = str(signal.get("previous_sample_cohort_hash") or "")
        if not current_cohort or current_cohort != previous_cohort:
            continue
        oracle_id = str(signal.get("oracle_id") or "")
        if not oracle_id:
            continue
        # Caller supplies only exact-printing rows linked to this Oracle ID;
        # collector-segment printings are explicitly excluded here.
        for printing_id, series in printing_prices.items():
            matching = [p for p in series if str(p.get("oracle_id") or "") == oracle_id]
            if not matching:
                continue
            sample = matching[0]
            if str(sample.get("market_segment") or "ordinary").lower() != "ordinary":
                excluded_collector += 1
                continue
            points = []
            for p in matching:
                pday = _day(p.get("observed_at"))
                try:
                    price = float(p.get("price"))
                except (TypeError, ValueError):
                    continue
                if pday is not None and price > 0:
                    points.append((pday, price))
            points.sort()
            origin = [(d, v) for d, v in points if d <= day]
            if not origin:
                continue
            origin_price = origin[-1][1]
            eligible += 1
            for horizon in horizons:
                target_day = day.fromordinal(day.toordinal() + horizon)
                tolerance_days = max(3, int(horizon * 0.1))
                future = [(d, v) for d, v in points if target_day <= d <= target_day.fromordinal(target_day.toordinal() + tolerance_days)]
                key = f"{horizon}d"
                if future:
                    forward_return = (future[0][1] / origin_price - 1) * 100
                    # Compare adoption with momentum on the same rows only;
                    # exclude an outcome when the price-only baseline lacks
                    # enough 30-day history to be evaluated.
                    prior = [(d, v) for d, v in points if day.fromordinal(day.toordinal() - 30) <= d <= day]
                    if len(prior) >= 2:
                        momentum = (prior[-1][1] / prior[0][1] - 1) * 100
                        matched_outcomes[key].append(forward_return)
                        by_format_outcomes[fmt][key].append(forward_return)
                        baseline_return = forward_return if momentum > 0 else 0.0
                        baseline[key].append(baseline_return)
                        by_format_baseline[fmt][key].append(baseline_return)

    def summarize(values_by_horizon: dict[str, list[float]], baseline_by_horizon: dict[str, list[float]]) -> dict[str, Any]:
        result = {}
        for key, values in values_by_horizon.items():
            base = baseline_by_horizon.get(key, [])
            result[key] = {
                "sample_count": len(values),
                "mean_forward_return_pct": round(mean(values), 3) if values else None,
                "median_forward_return_pct": round(median(values), 3) if values else None,
                "positive_return_rate_pct": round(sum(v > 0 for v in values) / len(values) * 100, 2) if values else None,
                "false_positive_rate_pct": round(sum(v <= 0 for v in values) / len(values) * 100, 2) if values else None,
                "price_only_baseline_sample_count": len(base),
                "price_only_baseline_mean_return_pct": round(mean(base), 3) if base else None,
                "predictive_lift_pp": round(mean(values) - mean(base), 3) if values and base else None,
            }
        return result

    # Compare adoption and momentum on the identical subset with enough prior
    # price history to evaluate the baseline; do not compare unequal samples.
    summary = summarize(matched_outcomes, baseline)
    by_format = {fmt: summarize({key: matched for key, matched in values.items()}, by_format_baseline[fmt]) for fmt, values in by_format_outcomes.items()}

    return {
        "status": "evaluated" if any(row["sample_count"] for row in summary.values()) else "insufficient_data",
        "adoption_trigger_count": eligible,
        "collector_printings_excluded": excluded_collector,
        "format_scope": sorted({str(row.get("format")).lower() for row in adoption_snapshots if str(row.get("format")).lower() in SUPPORTED_FORMATS}),
        "outcomes": summary,
        "by_format": by_format,
        "forecast_influence_enabled": False,
        "methodology": "Oracle-level adoption trigger; exact-printing ordinary-market returns; chronological forward outcomes only; no calibrated probability claim.",
    }
