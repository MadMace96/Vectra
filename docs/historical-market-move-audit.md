# Historical market move audit

The read-only API endpoint `GET /api/v1/market/historical-audit` scans imported
TCGplayer USD retail price history (normal/nonfoil, foil, and etched finishes kept separate) for large, dated price moves. It is intended
as a diagnostic layer before the forecast model is trusted.

## Default request

```http
GET /api/v1/market/historical-audit?days=365&limit=500&window_days=7&min_move_pct=30&min_start_price=0.25&max_events=100
```

Parameters are bounded by the API:
- `days`: 30–730, default 365.
- `limit`: 1–2,000 active `scope=market` printings, default 500.
- `window_days`: 3–30, default 7.
- `min_move_pct`: absolute percentage move threshold, default 30%.
- `min_start_price`: minimum starting price in USD, default $0.25.
- `max_events`: maximum returned events, default 100.

## What it does

- Detects positive spikes and negative dips separately.
- Uses the first usable observation on/after the target horizon, with at most
  three days of grace.
- The returned event sample is capped by `max_events` and balanced across price
  segment/direction/finish buckets; spike/dip counts describe that returned sample, not
  a census of every price movement.
- Suppresses overlapping windows for the same printing so a sustained move is
  not counted as many independent opportunities.
- Segments moves by the starting price: under $1, $1–5, $5–20, $20–100, $100+.
- Attaches matched archived news and timestamped market-driver observations as
  candidate evidence, including play, competitive, supply, and other dimensions
  when they are directly linked to a printing.
- Calls a news item knowable by Vectra only if its `first_seen_at` and publication
  timestamps predate the UTC start of the move's daily price date. Driver evidence
  must have both `observed_at` and `retrieved_at` before that boundary. Same-day
  items and late retrievals are retrospective because intraday ordering is unknown.
- Reports the total active market universe, sampled-universe percentage,
  earliest/latest observed dates, and counts of printings whose imported history
  spans at least 90, 180, or 365 days. Coverage uses distinct observation dates.
- Streams price rows from the database to avoid materializing the full ORM result set.

## Important limitations

This is a historical move and catalyst audit, **not yet a historical forecast
replay**. It does not establish that Vectra would have selected the card before
the move. The first pass uses active tracked market printings with imported
TCGplayer USD retail history. Normal/nonfoil, foil, and etched are analyzed as separate price series. It does not establish transaction volume, executable liquidity, inventory, or
causation. Driver observations are matched by printing ID in this pass; oracle-only
driver observations are not yet joined across printings. A missing archived news
or driver match does not mean there was no catalyst or demand signal.

The imported history may not cover the entire requested 365-day period or the
whole MTG market. The response includes printing and point coverage so sparse
history cannot be mistaken for a complete census. Do not interpret missing
observations as zero movement.

## Next validation layers

1. Compare historical move events with the model's archived daily forecast and
   Market Movers snapshots to measure pre-move selection and missed opportunities.
2. Expand historical event evidence to reprints, set releases, format legality
   changes, competitive results, Commander demand, and supply indicators.
3. Test candidate scoring changes on a time-separated holdout period against
   zero-change, momentum, and current-model baselines.
4. Promote no scoring change unless it improves out-of-sample results and does
   not materially degrade another price segment or direction.
