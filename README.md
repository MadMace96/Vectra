# Vectra Optima

**Find the low. Understand the catalyst. Sell the high. Compound the result.**

Vectra Optima is a data-driven MTG speculation and trading-intelligence platform. Its primary purpose is to identify attractive entries before demand is fully reflected in price, recognize strong exits before an opportunity deteriorates, and measure whether the complete trading cycle actually creates profit.

Magic: The Gathering is the first supported market. Collection and deck management support the intelligence workflow; they are not the product's central purpose.

## Core product purpose

Vectra is organized around two equally important decision engines:

1. **Buy engine — speculate on lows.** Find cards whose price may be below their evidence-supported future value. Evaluate playability, Commander and format demand, upcoming releases, new synergies, bans/unbans, tournament results, creator/community attention, supply, reprint exposure, liquidity, and historical price behavior. Identify entry ranges, catalysts, risks, and holding horizons.
2. **Sell engine — speculate on highs.** Identify attractive exits when price acceleration, demand, liquidity, catalyst maturity, supply changes, or historical spike behavior suggest the opportunity may be peaking or deteriorating. Compare online cash liquidation, LGS store credit, direct trade, and continued holding/reinvestment.

A forecast is useful only if it helps make a better decision. Vectra therefore evaluates **realizable net outcomes and profitable trading cycles**, not just percentage price changes or directional prediction accuracy.

## Core product modules

- **Market intelligence:** market-wide card/printing discovery, price history, liquidity and sales evidence where available, market movers, event/catalyst research, and source provenance.
- **Buy engine:** ranked low-entry opportunities with percentage upside, absolute dollar upside, risk, liquidity, catalysts, confidence/sample status, and suggested entry ranges.
- **Sell engine:** owned-position exit signals and market-wide high-price opportunities, with deterioration/peak evidence and comparable exit routes.
- **Trading portfolio and ledger:** positions, lots, quantities, acquisition cost, printing, trades, card-for-card exchanges, store-credit balances, cash proceeds, fees, and realized/unrealized performance.
- **Exit optimizer:** comparable net online cash proceeds, LGS credit at configurable trade-in rates, direct trade value, and deferred store-credit purchasing power during eligible promotions.
- **Event intelligence and backtesting:** historical spike/dip trajectories, catalysts, time-to-peak, retracement, stabilization, liquidity, and walk-forward strategy outcomes.
- **Collection and decks:** optional ownership overlay, Moxfield imports, printing selection, and organization that supports portfolio and exit decisions.

## Decision and accounting principles

- Rank candidates using both **relative return (%) and absolute dollar opportunity**. A tiny-dollar doubling must not automatically outrank a meaningful dollar opportunity.
- Separate ordinary-playable opportunities from premium/serialized/collector volatility.
- Evaluate market-wide opportunities, not only cards already in the user's collection.
- Distinguish observed facts, sourced evidence, hypotheses, and model-generated estimates.
- Preserve printing identity, quantity, lot-level cost basis, event time, retrieval time, and forecast information cutoff.
- Prevent future-data leakage in backtests; record misses as well as successful calls.
- Do not confuse market price with executable sale proceeds, cash, or store credit.
- Treat online fees, shipping, liquidity, sale probability, and effort as explicit assumptions or measured costs.
- Treat store credit as a separate asset from cash. The normal LGS trade-in assumption is 60% of market value; 70% is an alternate/better-offer scenario. These are user-configurable assumptions, not universal market facts.
- A 15% singles promotion can increase store-credit purchasing power only when the promotion is active and store-credit use and discount eligibility are confirmed. Do not assume discounts stack, credit expires, or all inventory is eligible.
- Card-for-card trades must transfer an explicit, auditable fair-value allocation into the acquired lots. Never count the same gain twice.
- Track cash invested, current inventory value, realizable cash value, store-credit balance, promotional purchasing power, realized profit, unrealized profit, and return on original cash separately.
- Research and decision support only; Vectra does not execute trades or guarantee returns.

## Current architecture

A modular monolith: responsive Next.js PWA, FastAPI service, PostgreSQL, and scheduled/background ingestion.

- `apps/web` — dashboard, collection, deck management, and API proxy routes
- `apps/api` — market data, card intelligence, competitive evidence, market-driver evidence, YouTube attention collection, and forecast evaluation
- `docs` — product, architecture, evidence, and development decisions
- PostgreSQL — persistent market observations, tracked printings, evidence, and (as implemented) portfolio/trading records

Production infrastructure currently uses Railway for the API and database. The web app is hosted separately on Vercel. The Vercel deployment pipeline is intentionally held until its prior deployment/quota history is diagnosed; do not trigger deployments as part of routine development. The portfolio workspace is currently unlisted and has no app-level login; the browser talks only to same-origin server routes, which keep the existing API token server-side. Anyone with the URL may access the portfolio, so do not treat it as private.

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
- A first functional speculation portfolio slice now exists on this branch: lot-level acquisitions, partial online exits, LGS credit trade-ins, direct card-for-card basis transfers, store-credit wallet entries, exit quotes, and exact-printing price/sell-signal matching. It is not deployed until production review and validation are complete.
- Full strategy automation, account-level isolation, unequal-value trade cash adjustments, explicit credit redemption, verified marketplace fee schedules, and complete trading-cycle backtests remain future work.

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
