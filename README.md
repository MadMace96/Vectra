# Vectra Optima

**Don't just show what moved. Explain why it moved, identify what might move next, and prove whether the prediction was right.**

Vectra Optima is a collectible-market intelligence and collection-management platform. Magic: The Gathering is the first supported market. The product combines collection and deck workflows with price history, market research, evidence-backed catalysts, forecast evaluation, and a growing evidence ledger for play, collector, fandom, scarcity, availability, and market behavior.

## Product principles

- Research and decision support only; the platform does not execute trades.
- Separate observed facts, sourced evidence, hypotheses, and model-generated estimates.
- Preserve source, event time, retrieval time, and forecast information cutoff.
- Prevent future-data leakage in historical analysis and backtests.
- Treat liquidity, availability, and data coverage as important context.
- Track forecast outcomes and misses, not only successful calls.
- Do not label attention as purchase intent or metadata as proof of scarcity.
- Do not publish a reliability claim until its sample gates and baselines are met.

## Current architecture

A modular monolith: responsive Next.js PWA, FastAPI service, PostgreSQL, and scheduled/background ingestion.

- `apps/web` — dashboard, collection, deck management, and API proxy routes
- `apps/api` — market data, card intelligence, competitive evidence, market-driver evidence, YouTube attention collection, and forecast evaluation
- `docs` — product, architecture, evidence, and development decisions
- PostgreSQL — persistent market observations, tracked printings, and evidence

Production infrastructure currently uses Railway for the API and database. The web app is hosted separately on Vercel. The Vercel deployment pipeline is intentionally being held while its prior deployment/quota history is diagnosed; do not trigger deployments as part of routine backend work.

## Implemented capabilities

- MTG printing metadata and daily market-price history ingestion, with Scryfall and TCGCSV-backed price sources and Cardbase historical-price integration.
- Collection and deck workflows, including Moxfield import paths.
- Market-wide candidate discovery and price-only 30-day estimates.
- News/catalyst context with conservative adjustments and retrospective catalyst evaluation.
- Walk-forward model evaluation against zero-change and momentum baselines.
- Five as-of starting-price evaluation tiers: under $1, $1–5, $5–20, $20–100, and $100+.
- Multi-dimensional market-driver evidence storage and evidence-coverage API.
- Optional YouTube creator-attention collection. This is an attention proxy, not purchase intent or a proven price driver.

## Important limitations

- The current forecast is an explainable momentum/trend heuristic, not a trained machine-learning model.
- Historical directional accuracy is descriptive and must be shown with sample size and reliability status.
- Forecast error guides are not calibrated probability intervals.
- Price history does not provide complete sales volume, listing depth, seller concentration, or true print-run supply.
- The market-driver evidence ledger is a foundation; not every dimension is populated with recurring, representative data, and those observations are not automatically included in the price forecast.
- Catalyst associations are hypotheses and retrospective correlations, not causal proof.
- Collection quantities and selected printings currently include browser-local state; they should not be represented as account-synced until authentication and server-side ownership are implemented.

## Development and validation

API:

```bash
cd apps/api
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
PYTHONPATH=. python -m unittest discover -s tests
uvicorn app.main:app --reload
```

Web:

```bash
cd apps/web
npm install
npm test
npm run build
npm run dev
```

Every backend behavior change must pass CI, deploy to Railway, and receive a deployment-scoped verifier for its user-visible/API claim. Frontend changes must pass the web test suite and production build. Do not trigger Vercel deployments without an explicit deployment decision and a verified safe path.

## Security

Never commit credentials, API keys, private user data, or production secrets. Use environment variables and deployment-provider secret storage. Never echo secrets into logs, PR descriptions, tests, or chat summaries.
