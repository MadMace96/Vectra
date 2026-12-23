# Vectra Speculation System

This document is the product contract for the two core engines and the portfolio cycle they serve. See [architecture.md](architecture.md) for module boundaries and [README.md](../README.md) for the product purpose.

## 1. Buy low: entry intelligence

The buy engine scans the entire supported market, not just the user's collection. It should surface opportunities before demand is fully priced in and explain the thesis in evidence-backed terms.

Each candidate should expose:

- Exact card printing and finish; current price and price timestamp.
- Proposed entry range and the price at which the thesis becomes unattractive.
- Absolute dollar upside and percentage upside as distinct measures.
- Expected horizon, catalyst timing, and whether the catalyst is confirmed, emerging, speculative, or already priced in.
- Playability and demand evidence across Commander and other relevant formats.
- Supply, reprint, sales velocity, liquidity, and quantity-exit constraints where data exists.
- Downside scenarios, thesis invalidation conditions, and data-quality limitations.
- Model version, evidence cutoff, sample size, and reliability status.

Do not rank on percentage change alone. Small-dollar moves can be useful, but a $1 to $2 doubling is only $1 gross per copy. Candidate ranking must also account for absolute dollars, entry cost, attainable quantity, liquidity, and risk.

## 2. Sell high: exit intelligence

The sell engine monitors both owned lots and market-wide opportunities. It looks for attractive exits and evidence that an opportunity is peaking, weakening, or becoming too risky to hold.

Evidence includes:

- Price acceleration, historical spike shape, and time since catalyst.
- Sales velocity and listing depth when available; price alone is not proof of demand.
- Demand broadening or narrowing across formats and deck archetypes.
- Hype/catalyst maturity, creator/community attention, and possible catalyst exhaustion.
- Reprint, supply, ban, rotation, and competitive metagame risk.
- Quantity-specific liquidity and expected execution costs.

Sell recommendations must compare at least four paths: sell online for cash, trade in for store credit, exchange directly, or hold/reinvest. A sell alert is not complete without showing why the route is preferred and the assumptions used.

## 3. Exit economics

For an owned lot, compare:

**Online cash net**

`expected sale proceeds - marketplace/payment fees - shipping - packaging - other selling costs`

**LGS credit**

`eligible market value × offered trade-in percentage`

The user's baseline scenario is 60% store credit, with 70% available as a better-offer scenario. Keep these as configurable assumptions and distinguish actual offers from hypothetical rates.

**Deferred promotional purchasing power**

When a confirmed 15% singles promotion is active and store credit is eligible:

`credit face value / (1 - 0.15)`

This is equivalent sticker-price purchasing power, not cash value. It is valid only for eligible singles and must not assume credit/discount stacking unless confirmed. A credit balance can be held for later; do not force immediate redemption or count it as cash.

**Direct card trade**

Record both sides at an explicit, conservative fair-value basis. Carry the outgoing lot's allocated cost basis into the incoming lot so a trade does not manufacture profit or double-count value.

## 4. Portfolio and lot accounting

The ledger is event-based and auditable. It records acquisitions, partial disposals, direct trades, online fees, shipping, credit issuance/redemption, and adjustments.

Track separately:

- Original cash contributed.
- Current market value of inventory.
- Estimated realizable online cash value.
- Store-credit face balance.
- Conditional promotion purchasing power.
- Realized cash profit/loss.
- Realized trade/credit value.
- Unrealized inventory profit/loss.
- Total return on original cash.
- Capital currently tied up and holding duration.

Support multiple lots of the same printing at different costs and partial exits. Preserve exact printing/finish and quantity. Do not silently average away lot-level cost basis.

## 5. Strategy evaluation

Measure each engine independently and as an end-to-end trading strategy.

Buy-engine outcomes: entry-to-peak return, entry-to-horizon return, maximum adverse excursion, time to catalyst, and liquidity-adjusted attainable return.

Sell-engine outcomes: exit value versus subsequent price path, avoided drawdown, missed upside, and realized net proceeds by route.

Full-cycle outcomes: net realized value after costs, holding duration, return on original cash, store-credit reinvestment efficiency, and whether the next acquired position outperformed alternatives.

Use walk-forward evaluation with strict information cutoffs. Include failed calls, delisted/illiquid positions, stale quotes, and realistic exit capacity. Do not claim profitability or calibrated odds until sample sizes, execution assumptions, and baselines support the claim.

## 6. User-facing workflow

Primary navigation should prioritize:

1. **Buy Opportunities** — ranked market-wide entries.
2. **Sell Opportunities** — exits for owned positions and market-wide high signals.
3. **Portfolio** — inventory, lots, cash, credit balances, and performance.
4. **Research** — catalysts, historical events, creator coverage, and evidence.
5. **Watchlist** — unowned cards and positions to monitor.
6. **Collection / Decks** — supporting organization and imports.

The dashboard should summarize the buy queue, sell queue, portfolio exposure, available store credit, and recent strategy outcomes. Collection ownership should enrich recommendations but never restrict market discovery.

## 7. Non-goals and safeguards

- Vectra does not execute purchases, sales, or trades.
- Forecasts are decision support, not guarantees.
- Never present market price as guaranteed cash proceeds.
- Never present store credit as cash.
- Never fabricate sales volume, liquidity, supply, or catalyst causation.
- Never let thinly traded premium/serialized printings dominate ordinary playable-card opportunity rankings.
- Never let one percentage metric dominate absolute dollars, risk, liquidity, and execution constraints.
