# Vectra Optima database storage and backup runbook

## Current guardrails

- Do not add write-heavy collectors or increase the daily market universe while Postgres is above 80% of its volume.
- Do not delete PostgreSQL history merely because an object-store upload succeeded. Require a full read-back comparison and a tested restore/read path first.
- The current Railway Postgres service has no configured volume backup schedule or existing volume backup.
- The latest measured volume usage was 433.8 MB of 503.3 MB (86.2%).

## Read-only storage audit

The API repository includes a read-only table-size report:

```bash
python -m scripts.storage_audit
```

Run it inside the `merx-api` Railway service environment, where `DATABASE_URL` is already available. It reports database size, the largest tables, index/table bytes, and PostgreSQL's estimated live/dead row counts. It does not execute writes, VACUUM, or schema changes.

The estimates help identify whether `external_price_observations`, `price_observations`, `forecast_snapshots`, or another table is consuming the volume. Use measured relation sizes—not assumptions—to choose a retention target.

## Existing S3-compatible historical-price archive

The codebase already has a lossless monthly archive for `external_price_observations`:

- Gzip-compressed JSONL, sharded by printing ID.
- Per-shard and monthly manifests with SHA-256 checksums and row counts.
- The monthly manifest is published last as the partition commit marker.
- `scripts.archive_historical_prices` supports dry-run by default.
- `--write` uploads the month, reads it back, and compares every row's natural key and exact values.
- The exporter never deletes or modifies PostgreSQL rows.

This is a historical-price archive, **not a full PostgreSQL backup**.

### Cloudflare R2 configuration

R2 Standard's published free allowance is 10 GB-month storage, 1 million Class A operations, 10 million Class B operations, and free egress. Usage above the allowance can incur charges. Use a bucket-scoped R2 S3 API token with only the permissions required for this archive.

Configure these variables on the Railway `merx-api` service (do not paste credentials into chat or commit them):

- `HISTORICAL_ARCHIVE_ENABLED=true`
- `HISTORICAL_ARCHIVE_BUCKET=<bucket-name>`
- `HISTORICAL_ARCHIVE_ENDPOINT_URL=https://<account-id>.r2.cloudflarestorage.com`
- `HISTORICAL_ARCHIVE_ACCESS_KEY_ID=<R2 access key ID>`
- `HISTORICAL_ARCHIVE_SECRET_ACCESS_KEY=<R2 secret access key>`
- `HISTORICAL_ARCHIVE_REGION=auto`

After configuring the bucket and variables, run a dry-run for one known populated month:

```bash
python -m scripts.archive_historical_prices --month YYYY-MM
```

Then upload and read-back verify it:

```bash
python -m scripts.archive_historical_prices --month YYYY-MM --write
```

The command must report `read_back_verified: true`. Keep the source rows in Postgres until a separate retention tool and restore test have been reviewed and approved.

## Full database backup remains separate

The historical-price archive does not include the rest of the application database (collections, tracked printings, metadata, forecasts, ingestion state, and other tables). A full logical Postgres backup and a tested restore procedure are still required before calling the database protected. Railway's built-in volume backups are not currently configured for this project.

Do not treat an R2 price-history archive as a substitute for a full database backup.
