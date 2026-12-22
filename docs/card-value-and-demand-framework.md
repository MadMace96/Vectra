# MERX card value and demand framework

## First principle: price is an outcome, not a cause

A card's market price is the clearing price produced by buyers and sellers. It is not itself a measure of intrinsic worth, desirability, scarcity, playability, or liquidity. A quoted price can be misleading when only a few copies are listed or when there are few recent sales.

MERX therefore separates the evidence that creates demand from the observed market outcome.

## Five value dimensions

### 1. Utility demand (play)
- Format legality and rotation/ban exposure.
- Deck adoption by format, copies per deck, and adoption trend.
- Competitive event participation, top-cut representation, and result context.
- Commander/casual demand, tracked separately from tournament play.
- Role in a strategy: enabler, payoff, interaction, mana, engine, finisher, or flexible staple.
- Co-occurrence with other cards and validated combo relationships.

Competitive adoption must be denominated by the public decklists actually imported. Top-cut representation is descriptive, not a causal win-rate estimate. A card's presence in a successful deck does not prove the card caused the result.

### 2. Collector demand (collectability)
- Character, creature, artist, artwork, treatment, frame, and set appeal.
- Nostalgia and iconic status.
- Franchise and cross-media collector overlap.
- Set/character completion behavior and premium-printing preferences.
- Condition, language, grading and authenticity where supported by data.

Collector demand must be measured separately by exact printing and finish where possible. Oracle-level card demand cannot explain why one artwork or treatment trades at a premium over another.

### 3. Fandom and attention
- Search interest, social discussion, creator coverage, community activity, and franchise/news attention.
- Cross-fandom events such as a new film, game, show, collaboration, or character announcement.
- Persistence and conversion: attention that leads to sales is more meaningful than a short-lived mention spike.

Attention is not the same as purchase intent. MERX should distinguish raw reach/mentions from engagement, search, actual sales, and sustained listing depletion. Platform coverage and sampling bias must be visible.

### 4. Supply and availability
- Rarity, release age, print history, special-product exclusivity, and reprint cadence.
- Reprint announcements, new supply releases, and likely substitute printings.
- Active listing count, depth by price, sales velocity, time-to-sale, and seller concentration when reliable data is available.
- Exact finish, condition, language and printing.

Scryfall printing metadata describes the product but does not reveal print-run totals or current inventory. Cardbase price history is not a supply feed. MERX must not label a card scarce merely because it is old, rare, or expensive.

### 5. Market behavior and catalysts
- Price momentum, volatility, drawdowns, mean reversion and cross-market differences.
- Buyout-like listing depletion, spread widening and thin-market warnings.
- Reprints, bans, rotation, tournament results, new synergies, franchise news, creator coverage and product releases.
- Whether a catalyst is new information or already reflected in price.

A catalyst is a hypothesis until its effect is measured. News mentions must not be counted as independent demand if they repeat the same underlying event.

## How the dimensions interact

The highest-interest setups can occur when independent forces reinforce one another:

- **Play + scarcity:** more players need a card while available copies are limited.
- **Fandom + premium printing:** collectors compete for a specific artwork, character or treatment.
- **Play + fandom:** a popular character also becomes competitively relevant.
- **Demand + supply shock:** interest increases while reprint supply is delayed or constrained.
- **Attention without conversion:** hype rises but sales, adoption and listing depth do not confirm it.
- **Demand overwhelmed by supply:** play or collector interest grows, but a reprint adds enough copies to suppress prices.

These are distinct regimes, not a single universal bullish score.

## Evidence model and scoring discipline

CardMarketDriverObservation stores each observation with:
- Oracle ID and/or exact Scryfall printing ID.
- Dimension and signal type.
- Provider and provider observation ID for idempotency.
- When the observation was true (observed_at) and when MERX retrieved it (retrieved_at).
- Raw metric and unit, optional normalized score (-1 to +1), confidence, source URL, and metadata.

A normalized score is only comparable when its adapter documents its scale, baseline, sampling window and missing-data behavior. Confidence describes evidence quality, not the probability that price will rise.

The API returns observations by dimension without blending unlike measurements. This is intentional: a universal score would create false precision before data coverage and predictive value are established.

## Learning loop

For each signal family, MERX should:
1. Save source data with as-of and retrieval timestamps.
2. Snapshot price, liquidity and availability outcomes before and after the observation.
3. Evaluate multiple horizons (for example 7, 30 and 90 days) using walk-forward splits.
4. Compare against price-only, momentum and no-change baselines.
5. Measure direction hit rate, MAE, large-move precision, range coverage, calibration and incremental lift.
6. Segment by exact printing, format, price tier, liquidity, reprint regime and demand dimension.
7. Keep features only when they add repeatable out-of-sample value; version every model and retain old evaluation results.

Prevent look-ahead bias: an observation can only influence a forecast after its observed_at and retrieved_at times. Later tournament results, reprint news or price data must never leak into an earlier forecast.

## What this implementation does not claim

The evidence ledger is a foundation, not a populated fandom feed. It does not yet collect social/search/creator metrics, live inventory, or collector sales automatically. It does not yet create a composite desirability score or use these observations in price forecasts. Those integrations should be added only after source access, coverage, sampling bias and terms are checked, then backtested.
