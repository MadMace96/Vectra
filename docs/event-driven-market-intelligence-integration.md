# Event-driven MTG market intelligence: integration plan

## Product decision

Event discovery is a first-class market-universe pipeline, not a collection feature and not another price-momentum score. It must run alongside the existing daily market analysis and produce two distinct outputs:
1. timestamped event research leads (spoilers, mechanics, Commander decklists, reprints, bans, tournament results, news);
2. price forecasts only when the event has sufficient evidence and a valid price model.

A research lead is not automatically a buy/sell signal. Preserve the evidence grade and uncertainty.

## Existing implementation findings (development branch audit)

- `POST /api/v1/market/research/collect` reads configured RSS/Atom research feeds and archives `NewsEvent` rows idempotently by URL hash.
- `NewsEvent.first_seen_at` correctly records when Vectra observed the item, separately from publisher date.
- `GET /api/v1/market/research` is read-only.
- The current collector only loads up to 2,000 active `TrackedPrinting` rows, then matches exact card-name mentions against those names. This is a collection/limited-tracking lens, not whole-market discovery.
- The current research archive stores article-level category and matched printing JSON, but does not yet preserve normalized event type, evidence grade, affected Oracle IDs, affected printing IDs independently of the user's collection, event first-seen source provenance, or structured product/set relationships.
- `build_market_signals_payload` has a rotating 2,000-printing daily market-analysis window. Commander synergy candidates are currently discovered from that window. This must not constrain spoiler/event discovery.
- Existing forecast snapshots preserve price and catalyst features, but do not yet preserve an immutable event-to-candidate attribution graph.
- The exact scheduler configuration that invokes research collection must be confirmed in deployment configuration before claiming daily execution. Do not create a second competing scheduler.

## Target architecture

### A. Daily discovery orchestrator

Add a single idempotent scheduled job named `event_market_discovery`, invoked by the existing daily market scheduler after source ingestion and before the daily forecast snapshot.

Job phases:
1. Fetch source indexes/feeds with bounded concurrency, per-source timeout, conditional HTTP requests (ETag/Last-Modified), retry/backoff and source health reporting.
2. Discover new and changed items since the last successful source watermark.
3. Normalize each item to an event record with canonical URL/hash, publisher, published time, first-seen time, event type, evidence grade, source excerpt, and source URL.
4. Extract set/product identifiers, card names, card text/mechanics, commanders, format, and named decklists.
5. Resolve names to Scryfall Oracle IDs and printing IDs using exact/alias-aware matching; ambiguous names go to manual/low-confidence review, never fuzzy auto-confirmation.
6. Expand each event to the complete relevant market universe using the bulk Scryfall catalog / local printing index, not TrackedPrinting and not the rotating 2,000-row analysis window.
7. Compute event impact features and store candidate-event edges.
8. Re-score event leads, preserve previous scores and evidence, and create a daily event intelligence snapshot.
9. Allow the normal forecast job to consume eligible event features, while preserving event-only research leads separately.
10. Emit run status, source freshness, rows scanned, new/updated events, candidates expanded, ambiguous matches, errors, and elapsed time.

The job must be safe to retry. Use unique source-event hashes and unique event/Oracle/printing/role edges. Persist per-source watermarks only after successful processing of that source. A partial source failure must not erase successful results from other sources.

### B. Source registry and coverage

Maintain a versioned source registry with:
- official Wizards/DailyMTG announcements, card image galleries, product pages, Banned & Restricted announcements, and WPN product/deck details;
- spoiler/card databases that expose card galleries and release timestamps;
- reputable MTG news RSS/Atom feeds;
- tournament/decklist sources for Standard, Pioneer, Modern, Legacy and Commander where available;
- community discussion as lower-grade early signal, not confirmation.

For each source store source type, URL, parser, enabled state, polling cadence, terms/rate constraints, last success, last attempted time, ETag/Last-Modified, and error state. Official source facts outrank third-party reporting; leaks are explicitly unconfirmed and must never be silently upgraded.

Do not claim comprehensive coverage unless source registry and daily run metrics demonstrate it. Expose stale or failed sources.

### C. Event taxonomy and evidence states

Event types:
- spoiler_new_card;
- spoiler_mechanic_or_rules;
- commander_decklist;
- reprint_confirmed;
- reprint_reported_unconfirmed;
- set_or_product_announcement;
- ban_or_unban;
- tournament_adoption;
- metagame_shift;
- community_hype;
- supply_or_distribution_change.

Evidence states:
- official_confirmed;
- official_preview;
- reputable_report;
- community_signal;
- leak_unconfirmed;
- mechanical_inference;
- disputed;
- withdrawn/incorrect.

Store `published_at`, `first_seen_at`, and (when available) `effective_at` separately. Only facts first observed at or before the forecast timestamp may enter that forecast.

### D. Full-market impact expansion

Do not use the user's collection as the universe. Use the complete indexed printing catalogue and Oracle-card text.

For new spoilers:
- Extract actual rules text, types, subtypes, keywords, mana value, color identity, and format legality.
- Find direct rules-text interactions and enablers first, then specific mechanic/tribal overlap, then broad thematic overlap.
- Enforce Commander color identity for Commander-specific leads.
- Find old cards that enable, protect, tutor, recur, copy, reduce costs for, or combo with the new card/mechanic.
- Include cards with low current price and low adoption if the interaction is genuinely specific; don't let EDHREC rank alone determine inclusion.
- Deduplicate Oracle identities for discovery, then fan out to distinct printings/finishes for price exposure.

For reprints:
- Resolve exact Oracle identity and every extant printing.
- Create downside exposure for accessible existing printings, but keep premium/serialized/Reserved List/special foil treatments segmented.
- Distinguish main-set, Commander-deck, box-topper, promo, and premium-only supply.
- Do not assume print-run quantities that are not published.
- Model the risk of new supply and price substitution, not a guaranteed decline.

### E. Event impact and forecast integration

Store separate feature groups:
- demand: direct synergy strength, Commander/format relevance, adoption proxies, new-deck inclusion, tournament uptake, community attention velocity;
- supply: reprint evidence, product channel, number of new variants, accessibility of reprint, prior scarcity, release timeline;
- market: exact-printing price, 7/30/90-day returns, volatility, price freshness, spreads/volume where actually available;
- evidence: source authority, first-seen timestamp, corroboration count, leak/confirmation state;
- history: comparable event class outcomes learned only from prior matured examples.

Generate separate outputs:
1. **Event research leads** — ranked by evidence and potential market impact; may be shown before calibrated price forecasting is possible.
2. **Upside forecasts** — expected price return and interval at 7/30/90 days when eligible.
3. **Downside/reprint-risk forecasts** — expected price return and interval at 7/30/90 days when eligible.
4. **Watch/avoid/uncertain** — insufficient evidence, stale price, ambiguous identity, or liquidity unavailable.

Do not blend the event score with model probability. A 90/100 event match score means strength of evidence/relationship, not a 90% chance of a price move.

### F. Dashboard experience

Add a separate "New intelligence" or "Set & news radar" lane to Spec Dashboard:
- New spoilers and event leads since last check;
- Potential beneficiaries (upside);
- Reprint and supply-risk candidates (downside);
- evidence badge and source link;
- affected printing, accessible price, premium treatment distinction;
- first-seen time, price freshness, catalyst explanation;
- 7/30/90-day scenario ranges only when supported;
- status: leak/unconfirmed, preview, official/confirmed, price forecast eligible, outcome maturing.

Keep the existing 15-up/15-down forecast lists distinct. Event leads should not pad those lists. A new spoiler should be discoverable even if no price forecast can yet be produced.

### G. Validation and learning

Persist immutable event-candidate edges and the feature state at first discovery. For every event lead, record exact printing price baseline and evaluate at 7/30/90 days.

Compare walk-forward:
- direct mechanical matches vs tribal matches vs broad-theme matches;
- official spoilers vs leaks vs third-party reports;
- reprint-exposed vs matched non-reprinted printings;
- event-aware rank vs price-only and momentum baselines;
- ordinary vs premium printings.

Report upside and downside independently, include denominators, coverage, missing outcomes, and calibration. Only incorporate event features into forecast weights after incremental out-of-sample lift is demonstrated.

### H. Tests and operational safeguards

Regression tests:
- new spoiler not in collection is discovered from full catalogue;
- new spoiler candidate outside today's 2,000-printing price window is still discovered;
- direct rules-text synergy outranks broad flavor overlap;
- Commander color identity respected;
- event/article duplicate is idempotent;
- source outage does not reset watermark or delete prior events;
- leak remains unconfirmed until official confirmation;
- reprint affects only exact Oracle identity and preserves distinct printing/finish segmentation;
- event first-seen timestamp prevents future-data leakage;
- stale prices prevent numeric forecast promotion but retain research lead;
- daily job retry does not duplicate events, edges, or snapshots;
- no source is represented as healthy when its last poll failed.

Operational:
- integrate with the existing scheduler after confirming its actual config; don't add a parallel cron.
- daily run should expose per-source freshness and errors.
- spoiler/event discovery should run at least daily; official gallery/news feeds should be polled more frequently if existing infrastructure and rate limits permit.
- preserve ingestion authentication and idempotency; no weakening safeguards.
- no production data mutation, merge, or deployment without explicit approval.

## Recommended implementation order

1. Confirm the existing scheduler and source registry.
2. Refactor current RSS collector so it no longer requires TrackedPrinting for article discovery; preserve its existing archive behavior.
3. Add full-catalogue Oracle/printing resolver and event-candidate edge persistence.
4. Add official spoiler/gallery and product/decklist adapters with source evidence states.
5. Add direct mechanic/reprint expansion and the Nauctis/Reaver Cleaver regression fixtures.
6. Wire the orchestrator into the existing daily job and expose run health.
7. Add dashboard event radar, then prospective outcome evaluation.
8. Only after walk-forward evidence, allow selected event features into numeric forecast weights.

Development branch only. No merge, production deployment, production-data changes, or relaxed eligibility rules without explicit user approval.
