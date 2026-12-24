# Play-adoption opportunity engine

## Purpose

The engine is the first evidence-composition layer for Vectra's two distinct market lanes:

1. **Emerging play opportunities** — independently observed deck adoption is accelerating before the ordinary market price has fully repriced.
2. **Confirmed play and market movers** — adoption and same-printing market movement are both visible.

It also isolates adoption/price divergence and structural-decline watch candidates. It does not treat a price decline as a buy signal or a price increase as proof of demand.

## Evidence contract

Each candidate is composed from four independent inputs:

- **Identity:** Oracle ID plus exact Scryfall printing ID, set code, collector number, finish, and optional Scryfall image URI.
- **Adoption:** distinct decklist counts in equal-length current and prior windows, number of independent builders, sample size, provider, and observation timestamp. Card copies are not deck adoption.
- **Market:** same-printing start/current prices, finish, price basis, observation count and freshness. Cheapest credible NM nonfoil is a separate spot quote and is never substituted into same-printing history. Its seven-day and current values retain their own printing IDs; a change in the cheapest available printing is explicitly flagged.
- **Catalysts and supply:** source URL, published time, Vectra first-seen time, catalyst type, and reprint/product risk.

A catalyst is eligible for an as-of thesis only if Vectra's first-seen timestamp is at or before the cutoff. A publication date by itself does not prove Vectra knew about it.

## First implementation boundary

`apps/api/app/opportunity_thesis.py` is a pure, deterministic evidence-composition function. It can be unit-tested without a database, API key, network call, or migration. The input contract is intentionally provider-neutral so EDHREC/Commander, Moxfield/decklist, TopDeck/competitive, official Wizards, and market-price adapters can be added without coupling the scorer to any one provider.

The existing `POST /api/v1/market-drivers/adoption-snapshots` endpoint now accepts a validated provider snapshot and persists its distinct-deck inclusion rate in the existing evidence ledger (no schema migration). It requires deck count, sampled-deck count, independent-builder count, equal-window metadata, provider identity, observation time, sampling method, and source URL. It rejects impossible sample counts and stores the underlying counts alongside the calculated percentage.

The score is a triage score, not a probability of profit. It keeps adoption, catalyst, and price-quality components visible. It does not infer sales velocity from daily price observations or claim liquidity from listing counts.

## Forecast discipline

The engine intentionally returns `resting_price_forecast.status = not_calibrated` and no numeric range. A 30–60 day resting-price range must not appear until a walk-forward model has been calibrated on timestamped historical inputs, compared against zero-change and momentum baselines, and shown to improve on matured outcomes. Forecasts must be stored with their input watermark and model version to prevent future-data leakage.

## Data gaps before UI promotion

- A reliable, permitted Commander deck-adoption feed with dated samples and independent-deck counts.
- Exact-printing lowest credible NM nonfoil listing snapshots (distinct from TCGplayer market price).
- Sales counts / transaction velocity and supply depth; current price observation frequency is not a substitute.
- Historical, as-of snapshots of adoption and catalyst evidence for walk-forward replay.

## Safety

This module makes no database changes, does not change existing production rankings, does not start imports, and does not tune model weights. It is a testable foundation only.


## Adoption snapshot ingestion payload

```json
{
  "oracle_id": "Scryfall Oracle UUID",
  "scryfall_id": "exact printing UUID",
  "card_name": "Example Card",
  "provider": "commander-deck-source",
  "provider_observation_id": "source-specific-stable-id",
  "observed_at": "2026-12-23T12:00:00Z",
  "window_days": 30,
  "distinct_deck_count": 24,
  "sampled_deck_count": 500,
  "independent_builder_count": 18,
  "sampling_method": "public_decklists_rolling_30d_v1",
  "source_url": "https://example.org/source"
}
```

The endpoint calculates a 4.8% inclusion rate and persists the raw counts. A provider must send comparable snapshots for adjacent windows before the engine can calculate adoption acceleration. The existing `GET /api/v1/market-drivers/cards/{oracle_id}` response now includes provider-specific `adoption_trends` when at least two snapshots exist at least one full window apart. The market-wide `GET /api/v1/market-drivers/adoption-trends` endpoint and the `/play-signals` web page expose those provider trends without filtering to the user's collection. It compares only matching provider, window length, and sampling method; it returns `building_history` until a valid prior window is available. The endpoint is a data contract; it does not itself scrape EDHREC, Moxfield, or other providers.
