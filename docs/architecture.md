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


## Persistent daily market-price tracking

The first persistent price-history implementation is in place:

- `tracked_printings` stores the exact Scryfall printing IDs added from a user's collection.
- `price_observations` stores one daily observation per printing, including nonfoil USD market, foil USD, etched USD, provider, and capture timestamp.
- `market_ingestion_runs` records each scheduled collection attempt and its outcome.
- FastAPI exposes authenticated tracking and ingestion endpoints plus a read-only price-history endpoint.
- The Next.js server routes proxy tracking/history requests so the shared API token is never sent to the browser.
- GitHub Actions runs the daily ingestion workflow at 07:17 UTC and can also be triggered manually.

**Price provenance:** Scryfall supplies the price fields. The nonfoil `prices.usd` field is labeled TCGplayer-reported market price in Vectra. This is not a direct TCGplayer API integration. Scryfall price fields are daily market estimates, not real-time executable quotes.

### Deployment configuration still required

Deploy `apps/api` as a Railway service with PostgreSQL attached. Configure these Railway variables:

- `DATABASE_URL` — Railway PostgreSQL connection string.
- `VECTRA_API_TOKEN` — long random shared secret.

Configure these Vercel project environment variables:

- `VECTRA_API_URL` — public base URL of the Railway API, without a trailing slash.
- `VECTRA_API_TOKEN` — the same shared secret.

Configure these GitHub Actions repository secrets:

- `VECTRA_API_URL` — same Railway API base URL.
- `VECTRA_API_TOKEN` — same shared secret.

The GitHub workflow will then collect daily prices for printings registered by the collection page. Until these services and variables are configured, the browser-local price history remains available as a fallback and the persistent collector will not run.
