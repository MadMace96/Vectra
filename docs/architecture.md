# Vectra Architecture

## Direction

Start as a modular monolith. Deploy the web application and API as separate services if useful, but keep one product codebase and explicit domain boundaries. Extract services only when operational evidence justifies it.

## Logical modules

1. **Catalog** — games, sets, printings, card identity, variants, identifiers.
2. **Market data** — prices, listings, sales, volume/liquidity observations, provider provenance.
3. **Events and catalysts** — bans, announcements, set releases, tournament results, creator coverage, buyout signals, and community attention.
4. **Research** — source-backed observations, analyst notes, and clearly labeled hypotheses.
5. **Forecasts** — prediction, target horizon, confidence, information cutoff, model/version, and eventual outcome.
6. **Watchlists** — user-selected cards and alert preferences.
7. **Reporting** — movers, market summaries, and explainable research briefs.

## Data integrity rules

- Store timestamps in UTC.
- Preserve both when an event happened and when Vectra learned about it, when available.
- Every external observation records its provider/source and retrieval timestamp.
- Do not overwrite historical observations; append new observations.
- A forecast records its information cutoff and model version.
- Backtests may only use information available at the forecast's historical cutoff.
- Label catalyst statements as observed, attributed, inferred, or unverified.
- Record forecast outcomes even when the prediction is wrong.

## Initial deployment shape

- Next.js PWA frontend
- FastAPI backend
- PostgreSQL database
- Scheduled/background worker for ingestion and evaluation
- GitHub as source of truth
- Proposed hosting: Vercel for web, Railway for API, worker, and PostgreSQL

Hosting is a proposed direction, not a completed deployment. Provider pricing and terms must be checked before launch.

## Near-term implementation sequence

1. Establish application shell and health endpoint.
2. Define catalog and market observation schemas.
3. Add a provider adapter interface and ingestion job.
4. Build watchlist and market-mover views using clearly labeled sample data.
5. Add catalyst research with source provenance.
6. Add forecast records and outcome evaluation.
7. Add authentication, user data isolation, and production operations before public user onboarding.
