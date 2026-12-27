# Prediction outcome audit ledger

## Purpose

Preserve every forecast exactly as it was known at its prediction timestamp, then score it only after the corresponding market-price outcome has matured. The ledger must support separate 7-, 30-, and 90-day horizons, upside and downside scorecards, calibration diagnostics, candidate-selection diagnostics, and comparisons against simple baselines.

## Existing persistence discovered

The API already has the beginnings of this ledger:

- `ForecastSnapshotRun` stores a dated run, model version, horizon, selection policy, counts, status, and source watermark.
- `ForecastSnapshot` stores an immutable per-printing forecast, as-of date, finish, starting price, projected price/change, confidence, signal, input watermark, compact feature snapshot, and forecast payload.
- The `uq_forecast_snapshot_run_printing` constraint prevents duplicate printing rows within one run.
- `GET /api/v1/market/forecasts/snapshots/evaluation` evaluates matured forecast snapshots. It currently filters runs by a 30-day maturity assumption and scores the run's configured horizon.
- `GET /api/v1/market/movers/evaluation` separately evaluates saved market-mover entries over forward windows.

Do not create a parallel ledger or duplicate these tables. Extend the existing snapshot and evaluation path.

## Required immutable forecast record

For every candidate considered (not only the selected top list), preserve:

- stable Scryfall printing ID, Oracle ID when known, set code, collector number, finish, and market segment;
- forecast ID/run ID, model version, prediction timestamp, as-of date, source watermark, and feature cutoff;
- starting price and price source/provider;
- one explicit forecast record per horizon (7, 30, 90 days), with predicted return, target price, forecast interval, direction, confidence, and interval/calibration status;
- candidate rank, selection status, exclusion reason, and duplicate/repeat count;
- price-only and momentum baseline predictions made from the same as-of inputs;
- catalyst/synergy evidence IDs and their first-observed timestamps;
- reprint, liquidity, spread, and data-quality risk flags with source timestamps.

A candidate that is evaluated but not selected must remain in the candidate audit so missed opportunities can be measured. The system must distinguish not-scored, ineligible, selected, and selected-but-not-forecastable states.

## Outcome rules

- A 7-, 30-, or 90-day outcome matures only after its target date. Use the first valid same-printing/same-finish observation on or after the target date and within a documented tolerance window. Record the actual observation date and provider.
- Never substitute a card-name aggregate, a different finish, or another printing for the forecast's exact printing.
- Preserve missing outcomes as awaiting data; do not count them as wins, losses, or zero returns.
- Record realized percentage and dollar change, absolute forecast error, direction result, and whether the candidate crossed the configured actionable-move threshold.
- Keep all score calculations reproducible from immutable forecast and price-observation rows.

## Required scorecards

Report each horizon independently and split upside and downside. At minimum include:

- sample count, matured count, missing-outcome count, and data-coverage rate;
- directional precision, recall, false-positive rate, missed-opportunity rate, and F1;
- MAE and median absolute error for predicted percentage return;
- calibration by confidence bucket (predicted probability versus observed frequency), Brier score, and calibration sample count; omit probability claims until actual calibration exists;
- forecast interval coverage and average interval width, explicitly labelled empirical rather than probabilistic unless calibrated;
- performance against zero-change, same-as-of price-only, and same-as-of momentum baselines;
- rank quality / top-k lift and results by market segment, price tier, format evidence, and printing finish.

Do not aggregate upside and downside into a single headline accuracy number. Show denominators beside every percentage.

## Selection and discovery diagnostics

Track daily candidate-universe size, unique printing coverage, new candidates, selected candidates, excluded candidates by reason, stale-price exclusions, repeated picks, and printing/finish mismatches. Measure whether a Commander synergy observation existed before the prediction cutoff and whether it adds incremental out-of-sample value over the same model without that evidence. A synergy match discovered after the cutoff is leakage and must be excluded from that forecast.

## Leakage and walk-forward safeguards

- Use event/first-seen timestamps, not only publication dates, to establish what was knowable at prediction time.
- Fit weights, thresholds, calibration maps, and interval residuals only on outcomes matured before each forecast origin.
- Keep training, calibration, and test periods chronological and non-overlapping.
- Never tune thresholds on the final holdout.
- Baselines must use the same eligible rows, prices, and observation windows as the candidate model.
- Reprints and product announcements may be features only after their first-observed timestamp.
- Do not infer liquidity from price history alone; mark it unavailable when volume/spread data is absent.

## Implementation sequence

1. Extend immutable snapshot payloads to include per-horizon forecasts and candidate-selection audit records without changing existing meanings.
2. Add an idempotent outcome evaluator that materializes exact-printing outcomes for 7/30/90 days and can safely rerun when late price observations arrive.
3. Add tests for maturity boundaries, exact finish/printing matching, missing outcomes, duplicate runs, future-data leakage, and upside/downside confusion.
4. Add separate upside/downside and baseline scorecards with explicit denominators and calibration eligibility.
5. Expose coverage, stale/repeated-pick, and missed-opportunity diagnostics to the dashboard only after API tests and UI tests pass.

## Release safety

This branch is development-only. Do not merge, deploy, mutate production data, or relax candidate/data-quality safeguards as part of this work. No forecast weight or threshold change is justified until the walk-forward scorecards show repeatable out-of-sample improvement.
