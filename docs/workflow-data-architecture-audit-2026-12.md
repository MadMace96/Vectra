# Vectra Optima workflow and data architecture audit

**Date:** 2026-12-22. **Scope:** Static review of current main-branch backend, core models, scheduled workflow, Next.js API proxies, architecture/value-framework docs, and test layout. This is a first-pass code audit; production query plans and live row-level data still require read-only database diagnostics.

## Executive summary

Vectra has useful foundations: raw price provenance, separate Oracle and printing identities, durable Cardbase checkpoints, source-attributed cultural signals, walk-forward evaluation, and a dry-run-first archive exporter. The highest-value next step is not another prediction feature. It is making collection, canonicalization, and evaluation deterministic and reproducible.

## Findings

### P0 — One owner for scheduled ingestion

**Evidence:** `apps/api/app/main.py` starts an in-process daily ingestion scheduler. `.github/workflows/daily-market-prices.yml` also schedules and calls the same ingestion endpoint. The API scheduler targets 15:17 America/New_York; the GitHub cron is fixed at 20:17 UTC, so the schedules diverge during daylight-saving time. The in-process asyncio lock is not shared across replicas.

**Risk:** Two replicas or the workflow and API scheduler can race before a completed run is visible. A long run can be considered stale after 20 minutes. Unique price keys may protect some writes, but duplicate upstream calls and misleading run metrics remain possible.

**Action:** Choose one scheduler owner (GitHub Actions is the simpler current choice), disable the in-process scheduler, and add a database-backed lease/idempotency key before scaling workers. Keep Cardbase's watchdog separate until its worker ownership is similarly hardened.

### P0 — Separate news collection from research reads

**Evidence:** `GET /api/v1/market/research` in `apps/api/app/market.py` fetches external feeds, matches articles, writes/upserts `NewsEvent`, and commits. The daily workflow calls this GET route for collection.

**Risk:** GET is treated by browsers, crawlers, retries, and caches as safe/read-only, but here it causes external requests and database writes. This makes cost, cadence, and auditability hard to control.

**Action:** Move collection to an authenticated POST or scheduled job. Make GET strictly read stored events. Record a collection run with source, fetched, deduplicated, matched, failed, request count, and elapsed time.

### P1 — One canonical market-series contract

**Evidence:** `PriceObservation` stores Scryfall daily price fields; `ExternalPriceObservation` stores raw Cardbase vendor/finish/type/currency points. `load_price_history_by_printing` filters eligible TCGplayer USD retail data, while endpoint/evaluation code also loads and interprets price data.

**Risk:** Eligibility, finish selection, null handling, date handling, and displayed-vs-forecast prices can drift.

**Action:** Create one read-only series builder keyed by printing, vendor, finish, price type, currency, and source policy. Return normalized points with provenance, coverage/missing-day metadata, and as-of time. Preserve raw values unchanged.

### P1 — Make forecasts reproducible

**Evidence:** Forecast/evaluation outputs are calculated on request. The architecture doc calls for information cutoffs and model versions, but reviewed core models do not include immutable forecast-run/result records.

**Risk:** A projection shown last week cannot be reliably reproduced after prices, news, or code change.

**Action:** Add immutable forecast snapshots containing model/config version, horizon, exact series key, as-of cutoff, data watermark/input feature snapshot, result, and creation time. Store matured outcome evaluation separately. Avoid persisting every exploratory request.

### P1 — Deterministic same-day price canonicalization

**Evidence:** `backtest_price_series` collapses points by date using dictionary assignment; the chosen point is last in input order, not explicitly latest `captured_at` or a documented provider precedence. `evaluate_price_series` sorts by date but does not first collapse same-day duplicates.

**Risk:** Input order can change backtest results. Multiple same-day rows can create artificial zero-duration returns and distort volatility.

**Action:** Group by date, choose the latest valid capture deterministically, document source precedence, then sort. Test shuffled input, duplicate dates, nulls, and conflicting same-day values. Share canonicalization between forecast, backtest, and display.

### P1 — Version database schema changes

**Evidence:** `database.py` runs `Base.metadata.create_all` on startup and includes hand-written conditional ALTER statements. There is no migration history/ledger in the repository tree.

**Risk:** Changes are hard to review, roll back, and reproduce; startup-time schema mutation can race across replicas.

**Action:** Adopt Alembic before further schema expansion. Apply migrations as a controlled release step; keep startup focused on readiness. Do not rewrite or drop existing tables as part of this transition.

### P1 — Database-backed Cardbase worker lease

**Evidence:** Cardbase has durable job and per-printing checkpoints, but watchdog/worker coordination uses process-local state and periodic resume logic.

**Risk:** Multiple replicas or watchdog/request races can resume the same job concurrently.

**Action:** Add a lease expiry, heartbeat, and fencing token per job. A worker must verify ownership before checkpoint updates. Retain bounded retries and rate-limit cooldowns.

### P2 — Measure indexes before changing them

**Evidence:** Price tables have composite unique constraints beginning with `scryfall_id`, plus separate indexes on `scryfall_id` and `observed_on`. Other tables have several single-column indexes.

**Opportunity:** Some may overlap, but model declarations alone cannot prove redundancy.

**Action:** Read `pg_stat_user_indexes`, `pg_stat_user_tables`, `pg_indexes`, and representative `EXPLAIN (ANALYZE, BUFFERS)`. Propose changes with measured size/read/write impact. Do not drop indexes based on static inspection.

### P2 — Consolidate Next.js proxy boilerplate

**Evidence:** Market API routes repeat environment lookup, token forwarding, URL construction, no-store fetch, JSON parsing, and error handling.

**Action:** Add a small typed server-only proxy helper with timeout policy, safe path construction, header forwarding, and consistent errors. Keep route-specific input validation; never expose arbitrary proxy paths or headers.

### P2 — Reconcile documentation and naming

**Evidence:** Code/API metadata says Vectra Optima, while docs and some proxy errors still say MERX. The architecture document contains older deployment/configuration descriptions.

**Action:** Label components active, dormant, proposed, or retired. Update scheduler ownership, service configuration names, and data lineage. Never put secret values in docs.

### P2 — Standardize operational/data-quality metrics

**Evidence:** Cardbase progress and evidence coverage endpoints exist, but run summaries and data quality are distributed across endpoint-specific JSON.

**Action:** Standardize source/job metrics: scope, attempted/succeeded/skipped/failed, retry count, rows/bytes, elapsed time, provider requests, and terminal reason. Add stale-feed, finish/vendor/currency coverage, duplicate-rate, implausible-move, and forecast/display-parity checks. Expose compact admin diagnostics without secrets or unbounded logs.

## Target workflow

1. Collect from one scheduled owner using bounded provider adapters.
2. Validate identity, units, timestamps, provenance, duplicates, and plausibility.
3. Persist raw source observations idempotently; never destroy provenance.
4. Canonicalize through one shared market-series contract.
5. Derive shared features for returns, volatility, liquidity proxies, attention, competitive adoption, and catalysts.
6. Snapshot forecasts with exact inputs/cutoffs and model version.
7. Evaluate matured forecasts against zero-change and momentum baselines using leakage-safe walk-forward splits.
8. Present price, movement, sample count, source coverage, as-of time, and reliability state consistently.
9. Archive only after integrity and forecast-parity checks; PostgreSQL remains authoritative until a separately approved retention plan.

## Implementation order

1. Scheduler ownership and ingestion idempotency.
2. Separate news collection POST/job from read-only GET.
3. Deterministic same-day canonicalization and shared series builder.
4. Standard run metrics and data-quality checks.
5. Immutable forecast snapshots and outcome records.
6. Cardbase worker leases.
7. Versioned schema migrations.
8. Read-only DB index/query-plan audit, then evidence-based tuning.
9. Shared typed Next.js proxy helper and docs cleanup.
10. Archive compression/read benchmarks before enabling object storage.

## Boundaries observed

No historical observations were deleted or rewritten. No database indexes were changed. No paid resources or object-storage bucket were provisioned. No bulk Cardbase/social ingestion was triggered. Archive remains opt-in; PostgreSQL remains authoritative.
