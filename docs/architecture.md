# Vectra Architecture

## Direction

Start as a modular monolith. Deploy the web application and API as separate services if useful, but keep one product codebase and explicit domain boundaries. Extract services only when operational evidence justifies it.

Vectra's primary product purpose is speculation decision support: identify attractive low entries, identify high-quality exits, and measure complete trading cycles. Collection and deck management are supporting ownership/context features.

## Core decision loop

`Market evidence → Buy candidates → Acquired lots → Position monitoring → Exit decision → Cash / store credit / card trade → Reinvestment → Outcome evaluation`

Both buy and sell decisions consume the same evidence platform, but use different objective functions:

- **Buy:** expected upside versus entry cost, downside risk, liquidity, catalyst timing, reprint/supply risk, and evidence quality.
- **Sell:** realizable cash proceeds, trade-credit value, direct-trade value, hold/reinvest alternative, liquidity, and probability/cost of execution.

A card's market price is not the same as its realizable cash value or store-credit value.

## Logical modules

1. **Catalog** — games, sets, printings, card identity, variants, identifiers.
2. **Market data** — prices, listings, sales, volume/liquidity observations, provider provenance.
3. **Events and catalysts** — bans/unbans, announcements, set releases, tournament results, creator coverage, buyout signals, and community attention.
4. **Research and evidence** — source-backed observations, analyst notes, attribution, hypotheses, confidence, and evidence coverage.
5. **Forecasts and evaluation** — prediction, target horizon, confidence, information cutoff, model/version, eventual outcome, and walk-forward strategy evaluation.
6. **Buy engine** — market-wide opportunity discovery, entry range, relative and absolute upside, risk, liquidity, catalyst, and candidate ranking.
7. **Sell engine** — owned-position and market-wide exit signals, peak/deterioration evidence, exit timing, and route comparison.
8. **Portfolio and trading ledger** — accounts/balances, positions, printing-level lots, acquisitions, disposals, direct trades, fees, store-credit movements, and lot allocation.
9. **Exit optimizer** — online sale net proceeds, LGS credit offers, direct-trade value, deferred credit value, and reinvestment alternatives.
10. **Watchlists and alerts** — market-wide watchlists, owned-position alerts, user thresholds, and actionable signal queues.
11. **Reporting** — buy/sell queues, market summaries, portfolio performance, trading-cycle attribution, and explainable research briefs.
12. **Collection and decks** — optional ownership/deck organization, imports, and printing selection.

## Ranking and decision rules

- Keep percentage return and absolute dollar gain as separate features. A $1 to $2 move is +100% but only +$1; it must not automatically outrank a $10 to $20 opportunity or a larger-dollar opportunity.
- Preserve separate ordinary-playable and premium/serialized/collector segments.
- Rank market-wide candidates independently of whether the user owns them; owned positions add portfolio-aware context.
- Treat liquidity and the ability to exit the desired quantity as first-class constraints. Do not extrapolate one thin sale or a stale listing into executable value.
- Separate observed price changes from forecasts and from catalyst hypotheses.
- Distinguish temporary demand dips from structural demand/supply deterioration.
- Show sample size and reliability status; suppress calibrated-probability language until calibration gates are met.
- Buy and sell engines must be evaluated separately and as complete trading cycles.

## Trading ledger and accounting model

The ledger must preserve immutable, auditable events rather than only editing a current balance.

Core records (logical model; physical schema may evolve):

- **Instrument/printing:** canonical card and exact printing/finish identity.
- **Lot:** quantity, acquisition timestamp, acquisition channel, unit cost basis, and source transaction.
- **Trade event:** buy, online sale, LGS trade-in, card-for-card exchange, fee, shipping, credit issuance, credit redemption, or adjustment.
- **Position allocation:** quantity and cost basis consumed by a disposal or exchanged into acquired lots.
- **Cash account:** actual cash invested and received.
- **Store-credit account:** store, balance, issued/redeemed amounts, terms, and provenance.
- **Promotion:** dates, discount, eligible categories, credit eligibility, stacking rules, and source/confirmation status.
- **Valuation snapshot:** market estimate, timestamp, source, and separately estimated executable cash/credit values.

Accounting requirements:

- Support partial disposals and multiple acquisition lots (FIFO or explicitly selected lot accounting; never silently blend cost basis).
- For a direct card trade, record both sides at an explicit fair-value basis and allocate the outgoing basis to the incoming lot. Preserve the trade event so value is not counted twice.
- Store credit is not cash and is not realized cash profit. Report its face value separately from estimated purchasing power.
- Track realized cash P&L, realized store-credit value, unrealized inventory P&L, fees, and total strategy return separately.
- Preserve original cash contributed so recycled trade value is not misreported as new cash investment.
- Credit balance changes only on recorded issuance, redemption, expiration (if terms confirm), or adjustment.
- Allow the user to configure the default LGS rate (currently 60%) and alternate offer scenarios (e.g. 70%).
- Model the user's 15% singles promotion as conditional. Apply the purchasing-power multiplier only when active and confirmed eligible; never assume store-credit stacking or universal inventory eligibility.
- Compare exits on consistent economic terms: online net cash after actual/estimated fees and shipping; trade credit at face value and optionally its discounted-purchase equivalent; direct trade at conservative realizable value; or hold/reinvest as a risk-adjusted alternative.
- Every estimate must label assumptions, source freshness, and execution uncertainty.

## Data integrity rules

- Store timestamps in UTC.
- Preserve both when an event happened and when Vectra learned about it, when available.
- Every external observation records its provider/source and retrieval timestamp.
- Do not overwrite historical observations; append new observations.
- A forecast records its information cutoff and model version.
- Backtests may only use information available at the forecast's historical cutoff.
- Label catalyst statements as observed, attributed, inferred, or unverified.
- Record forecast and strategy outcomes even when calls are wrong.
- Never claim complete volume, listings, supply, or liquidity coverage when source data does not provide it.

## Initial deployment shape

- Next.js PWA frontend
- FastAPI backend
- PostgreSQL database
- Scheduled/background worker for ingestion and evaluation
- GitHub as source of truth
- Vercel for web, Railway for API, worker, and PostgreSQL

The Vercel deployment pipeline is intentionally held until its prior deployment/quota history is diagnosed. Do not trigger deployments as part of routine work.

## Implementation sequence

1. Preserve and improve market-wide price/catalyst evidence and historical event coverage.
2. Formalize shared buy/sell signal contracts and ranking explanations; keep current forecasts labeled as heuristics until validated.
3. Implement immutable trading events, lots, positions, and store-credit accounts with migration/backfill safety.
4. Implement exit comparison with configurable online costs, 60% default / 70% scenario LGS rates, and conditional 15% promotion purchasing power.
5. Add portfolio-aware sell signals and reinvestment recommendations.
6. Add strategy backtests that include entry cost, quantity, fees, liquidity, exit route, holding period, and realized outcomes.
7. Build the primary Buy Opportunities and Sell Opportunities workflows; retain collection/decks as supporting navigation.
8. Gate all production changes on tests, migrations review, CI, and deployment-scoped verification.

## Existing market-price tracking

The first persistent price-history implementation is in place:

- `tracked_printings` stores exact Scryfall printing IDs added from a user's collection.
- `price_observations` stores daily observations per printing, including nonfoil USD market, foil USD, etched USD, provider, and capture timestamp.
- `market_ingestion_runs` records each scheduled collection attempt and its outcome.
- FastAPI exposes authenticated tracking and ingestion endpoints plus a read-only price-history endpoint.
- Next.js server routes proxy tracking/history requests so the shared API token is not sent to the browser.
- GitHub Actions runs daily ingestion and can also be triggered manually.

**Price provenance:** Scryfall supplies the price fields. The nonfoil `prices.usd` field is labeled TCGplayer-reported market price in Vectra. This is not a direct TCGplayer API integration. Scryfall price fields are daily market estimates, not real-time executable quotes.
