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


## Implementation follow-through — December 22, 2026

The following audit items have now been implemented and merged:

| Area | Follow-through |
|---|---|
| Daily ingestion ownership | API in-process daily scheduler removed; GitHub Actions is the scheduled owner. Workflow concurrency now prevents overlapping runs. |
| Research collection | External feed collection moved to authenticated POST; research GET is read-only. |
| Canonical price series | Shared finish selection is used across market signals, catalyst evaluation, and category priors. Duplicate daily observations are resolved deterministically by capture time. |
| Cardbase import | Historical lookups are batched per printing; invalid zero/non-finite values can be filled by positive Cardbase prices without overwriting valid Scryfall values. |
| Coverage diagnostics | 30/90/180-day coverage windows are aggregated in one database scan. |
| Schema management | Alembic version ledger and startup advisory lock are active. Existing schema adoption is non-destructive. |
| Forecast history | Daily top-50 forecast snapshots record model version, horizon, finish, source watermark, compact features, and full forecast payload. |
| Live evaluation | Matured snapshots are evaluated against actual prices using the original finish, with MAE, directional accuracy, zero-change and momentum baselines, and news-overlay lift. |

### Storage and composite-index determination

**Decision: retain the existing composite uniqueness index; do not rebuild the historical-price table now.**

The latest read-only database audit showed approximately 734,000 external price observations. The table is about 96.5 MB, its indexes about 110.6 MB, and the large composite unique index about 82.4 MB. That index enforces the natural identity of a price observation (printing, vendor, finish, price type, currency, and observed date); it is not a redundant lookup index.

The PostgreSQL volume is 500 MB with approximately 393 MB used and 107 MB free. An in-place table/index rebuild would temporarily need the old and replacement structures plus migration/WAL headroom, so it is not safe to attempt on the current volume. Removing the index would weaken duplicate prevention and upsert correctness.

The importer has been changed to batch existing-row lookups per printing rather than querying once per historical observation. This reduces the pressure that made the index look like an obvious space-saving target. We still need post-import telemetry to quantify the production reduction. A normalized-dimension redesign may be reconsidered later, but only after a measured storage/latency comparison in an isolated environment and a safe migration plan.

### Verification and remaining work

- The API deployments containing the scheduler, read-only research, canonical series, Cardbase, migration, snapshot, and evaluation changes have been health-checked on Railway.
- The snapshot collection route is deployed and registered. The first actual daily snapshot write is pending the next scheduled workflow run; the evaluator correctly reports a warming-up state until the 30-day horizon matures.
- The live snapshot evaluator is intentionally limited to the top-50 shortlist. Its metrics are not an unbiased estimate of accuracy across every tracked printing; the walk-forward backtest remains the broader evaluation.
- Cardbase worker ownership still needs a database-backed lease/heartbeat before running multiple API replicas.
- Post-batching Cardbase query statistics should be measured after the next legitimate import. No bulk import was triggered for this audit.
- No index was dropped, no historical price rows were deleted or rewritten, no paid resources or object-storage buckets were provisioned, and the optional archive remains disabled.
