# Full PostgreSQL backups to Cloudflare R2

## Scope and safety

The backup job creates a complete logical backup of the Vectra PostgreSQL
database using `pg_dump` custom format. PostgreSQL cluster-wide roles and
server configuration are not part of a per-database `pg_dump`; the restore
uses the target database owner and intentionally omits source ownership/ACLs. It is separate from the monthly
`external_price_observations` archive: it includes the whole database schema
and data, not just price history.

The job is non-destructive. It does not delete or update database records,
overwrite prior backup objects, apply migrations, or prune old backups. Each
run writes a uniquely named object below `database-backups/`, reads the uploaded
object back, checks its byte count and SHA-256 checksum, and publishes a JSON
manifest only after verification succeeds.

Cloudflare R2 provides server-side encryption at rest. The bucket should remain
private; credentials must be scoped to object read/write access for this bucket.
Never print or commit credentials.

## Railway service

Create a separate Railway service from this repository with root directory
`/apps/backup`. Its Dockerfile is based on the official PostgreSQL 18 image (matching the live
Railway server) and installs Python plus the S3 client.

The first deployment is deliberately a one-shot run with no cron schedule. This
lets us verify a complete backup and perform an isolated restore before enabling
recurring jobs. After restore validation, set the Railway cron schedule to
`15 3 * * *` (daily at 03:15 UTC). Do not enable the schedule before then.

Configure these service variables:

| Variable | Value |
| --- | --- |
| `DATABASE_URL` | Railway reference to the production Postgres service's private `DATABASE_URL` |
| `BACKUP_BUCKET` | `vectra` |
| `BACKUP_ENDPOINT_URL` | Existing Cloudflare R2 S3 endpoint |
| `BACKUP_ACCESS_KEY_ID` | Bucket-scoped R2 access key ID |
| `BACKUP_SECRET_ACCESS_KEY` | Matching bucket-scoped R2 secret |
| `BACKUP_REGION` | `auto` |

Set the R2 variables directly on the backup service as private variables; do
not copy their values into source control or logs. Do not reuse the historical
archive feature flag. Keep `HISTORICAL_ARCHIVE_ENABLED=false`.

## Verification and recovery

A successful job log reports the object key, byte count, SHA-256 checksum, and
`read_back_verified=true`. A manifest is not written if upload read-back fails.
A failed job exits non-zero so Railway marks that run as failed.

To restore, first download a selected dump and verify its checksum against the
manifest. Restore into a new, isolated PostgreSQL database, never over the live
production database during the initial recovery test:

```bash
sha256sum --check backup.sha256
createdb vectra_restore_test
pg_restore --exit-on-error --no-owner --no-privileges \
  --dbname vectra_restore_test vectra-postgres.dump
```

The manifest currently records `restore_tested=false`; a successful upload and
read-back is not the same as a proven restore. After the first isolated restore,
record the restore date and validation results separately.

## Retention

No automated deletion or lifecycle expiration is configured in this first
version. Keep backups until a restore has been tested and the desired retention
policy is confirmed. Then add a separately reviewed retention policy (for
example, 14 daily, 8 weekly, and 12 monthly recovery points). Do not prune
backups as part of the backup job itself.

## Rollout checklist

- [ ] Review and merge the backup-service change.
- [ ] Create the Railway service with root directory `/apps/backup`.
- [ ] Add the six environment variables above using Railway variable references
      for the database URL and private values for R2 credentials.
- [ ] Deploy once and confirm the job exits successfully.
- [ ] Confirm the object and manifest exist in the private R2 bucket.
- [ ] Restore the dump into an isolated database and validate tables/row counts.
- [ ] Only after restore validation, configure the daily 03:15 UTC cron schedule.
