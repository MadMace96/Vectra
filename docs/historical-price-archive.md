# Historical price archive design

## Operating model

PostgreSQL remains Vectra's operational store. The optional object archive stores
monthly, gzip-compressed JSON Lines partitions split into 256 deterministic printing-ID shards under
`external-price-observations/YYYY/MM/`. A month manifest is published last and lists only complete shards. Each row preserves the original
printing ID, vendor, finish, price type, currency, observation date, raw decimal,
provider, and capture timestamp. A sibling manifest records format version,
row count, date bounds, and SHA-256 of the compressed object.

This first phase is deliberately read-only from the application's perspective:
the forecast history loader can read archived partitions when the feature flag
is explicitly enabled, and PostgreSQL rows win on duplicate natural keys.
Only TCGplayer retail USD rows are admitted to the existing USD forecast series.
All other vendor/currency/price-type records remain preserved in the archive
without being mixed into USD price calculations.

## Configuration

The feature is disabled unless `HISTORICAL_ARCHIVE_ENABLED=true`. When enabled,
configure the S3-compatible bucket, endpoint, access key, secret key, and region
using the `HISTORICAL_ARCHIVE_*` environment variables. Cloudflare R2 is the
intended first provider; its endpoint is S3-compatible.

No bucket is created by this code. No credentials are provisioned. No production
rows are copied, removed, or compacted by this change.

## Safety gates before retention migration

A future migration tool must:
1. Export a complete month from PostgreSQL without mutating source rows.
2. Upload the compressed partition and manifest.
3. Read the object back and verify checksum, row count, key dimensions, and date bounds.
4. Compare archive natural keys and exact decimal values with PostgreSQL.
5. Exercise the forecast loader against both stores and compare outputs.
6. Require a separate explicit operator action before deleting any source rows.
7. Keep recent hot data in PostgreSQL and preserve all raw historical observations.

Do not use lossy weekly/monthly averages: daily observations are needed for
volatility, spikes, backtesting, and forecast evaluation.


## Export procedure

The exporter is dry-run by default and targets one complete calendar month:

\`\`\`bash
cd apps/api
PYTHONPATH=. python scripts/archive_historical_prices.py --month 2026-07
\`\`\`

Only after the bucket and credentials are configured should an operator request
an upload:

\`\`\`bash
cd apps/api
PYTHONPATH=. python scripts/archive_historical_prices.py --month 2026-07 --write
\`\`\`

The exporter refuses to replace an existing monthly object unless
\`--overwrite\` is also supplied. After upload, it reads the object and manifest
back and compares every natural key, raw decimal, provider, and capture time
against PostgreSQL. A mismatch stops the process. The exporter never deletes
PostgreSQL rows; a separate retention migration is still required and is not
implemented in this phase.


## Selective reads and request cost

A single monolithic monthly gzip file would force every card-history request to
download and decompress the entire month, even when the user requests one
printing. That is not an acceptable query pattern. Format version 2 splits each
month into 256 deterministic shards based on the printing ID. The reader derives
the relevant shard IDs from the requested printings and fetches only those
objects, with at most 16 concurrent reads. Each export uses a fresh versioned
prefix, then atomically updates the month manifest, so readers never observe a
mixture of old and new shard files during a replacement. This trades a bounded number of
object requests for substantially less irrelevant data transfer and decompression.

The archive remains disabled by default. Before enabling it in production, test
representative single-card, 200-printing evaluation, and 2,000-printing signal
requests against a populated test bucket. Record object GET count, compressed
bytes read, p50/p95 endpoint latency, and forecast output parity against the
PostgreSQL-only result. Tune shard count only from those measurements.
