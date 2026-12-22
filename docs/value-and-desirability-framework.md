# MERX value, desirability and market movement framework

## The three questions are different

MERX must never treat these as synonyms:

1. **Value**: what a buyer is willing and able to pay for this exact printing in the current market.
2. **Desirability**: how strongly different buyer groups want it, and why.
3. **Movement**: whether demand, supply, liquidity, expectations or market structure are changing enough to move the clearing price.

A quoted price is an observed outcome, not an explanation of intrinsic value. A listing price is an asking price, not proof of a completed sale. A high price can coexist with low liquidity; a card can be desirable but difficult to sell at the displayed ask.

## Six independent demand and value dimensions

### 1. Play and competitive utility
Evidence: format legality as known at the time, deck adoption, copies per list, archetype breadth, event size, top-cut representation, match results where available, role necessity, substitute availability, and metagame trajectory.

Separate competitive formats from Commander. A card's demand in one format must not silently stand in for demand in another. A small event or one breakout deck should not dominate the signal.

### 2. Collector and aesthetic desirability
Evidence: exact artwork and illustration, artist, character/subject, frame and border, foil/etched/serialized treatment, full-art/textless status, promo type, language, condition/grade where sourced, first-printing context, and collector-specific variants.

Scryfall printing metadata supplies descriptive attributes, not a measured collector-demand score. Rarity labels and special treatments are not equivalent to actual surviving supply or sales demand.

### 3. Fandom and cultural attention
Evidence: licensed universe/franchise, character and story relevance, crossover audience, nostalgia, media releases, creator/community attention, convention and product announcements, and sustained source-attributed mentions or engagement.

A fandom signal should be separated from a gameplay signal. Attention is not a purchase, and social engagement can be noisy, duplicated, manipulated or short-lived. Record source, original item, publication time, first-seen time, target card/printing, category, theme tags, engagement/mention counts when available, and evidence confidence. Deduplicate source items and avoid treating reposts as independent buyers.

### 4. Supply and scarcity
Evidence: exact-printing count and release history, rarity, print run only when verified, reprint history and announced reprint risk, serialized/limited production evidence, active listing count and depth, inventory changes, sales velocity, condition/grade segmentation, and availability by region/marketplace.

A Reserved List flag is a policy attribute, not a guarantee of future appreciation. Rarity, age, and low listing count are imperfect proxies. Cardbase price history does not establish inventory or print-run size. MERX must not call a card scarce merely because its price is high or its chart is rising.

### 5. Market quality and behavior
Evidence: completed-sale prices, transaction volume, bid/ask spread, listing depth, turnover, volatility, price gaps, momentum, mean reversion, and cross-market differences for the same finish/printing.

Separate actual transactions from asks. Thinly traded cards can show dramatic percentage moves on very little activity. A price spike with falling depth and few sales may be a fragile move rather than broad demand.

### 6. Catalysts and expectations
Evidence: tournament results, new deck discovery, bans/rotation, set announcements, reprints, product drops, franchise news, creator coverage, and seasonal events.

Store the event's publication/first-seen time. Backtests may use only information that was available at the forecast timestamp. Never backfill a future announcement into a historical prediction.

## Convergence and substitution

The strongest candidate is not simply the card with the highest single score. MERX should look for independent dimensions strengthening together:

- Competitive adoption plus limited supply.
- A major fandom catalyst plus a desirable treatment.
- New gameplay relevance plus collector appeal.
- Sustained cultural attention plus rising completed-sale velocity.
- Multiple formats wanting the same card while few close substitutes exist.

Also model negative interactions. A reprint can add supply; a functional substitute can weaken demand; a new product can divert collector attention; a popular deck can use a cheap interchangeable card rather than the premium printing. Oracle-level demand and printing-level premium demand must be distinguished.

## Model architecture

Keep separate, timestamped feature families for competitive utility, collector attributes, cultural attention, supply, market behavior, and catalysts. Then test a transparent ensemble against a price-only baseline and a momentum baseline.

Do not assign permanent arbitrary weights and call the result a valuation. Learn weights only from out-of-sample evidence, using walk-forward tests and ablations. Report which evidence exists, missing-data coverage, sample size, and the contribution of each dimension. Calibrate separate models for formats, printings/finishes, liquidity tiers and market regimes when enough data exists.

## What the current code establishes

- Oracle profiles and exact-printing profiles remain separate.
- Scryfall supplies descriptive collector attributes (artist, illustration ID, flavor name/text, frame, border, promo types, full-art, textless, story-spotlight, variation, security stamp and watermark).
- A sourced cultural-signal table can retain card- or printing-level observations with source URL, source item ID, timestamps, tags, engagement/mention counts, sentiment and evidence confidence.
- Cultural ingestion requires the MERX API token and HTTPS source URLs; repeated source items are upserted by source and target.
- These are data foundations, not a live fandom crawler or a validated collector-demand predictor. No external popularity feed should be claimed until a licensed/reliable source is actually connected and its data is observed.

## Evaluation rules

For each new signal family, compare:
1. Price-only baseline.
2. Price plus competitive features.
3. Price plus collector/fandom features.
4. Price plus supply and liquidity features.
5. Combined ensemble.

Evaluate direction accuracy, precision/recall for large moves, MAE, forecast-range coverage, turnover/liquidity sensitivity, and performance by price tier and format. Include zero-change and momentum baselines. Use only features timestamped at or before each forecast origin. If a new signal does not improve stable out-of-sample results, keep it descriptive rather than letting it influence the forecast.
