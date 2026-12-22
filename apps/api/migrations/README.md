# API database migrations

Vectra Optima uses Alembic to version schema changes. The API runs migrations during startup while holding a PostgreSQL advisory lock, so simultaneous API replicas cannot apply the same revision concurrently.

## How startup adopts a database

- **Fresh database:** the current SQLAlchemy metadata creates the schema, then Alembic stamps the current head. There is no historical data to backfill.
- **Existing database without an Alembic ledger:** the application creates only missing tables from the pinned baseline table list, then applies the non-destructive `0001_baseline` adoption revision and any later revisions.
- **Already-versioned database:** only unapplied Alembic revisions run.

The baseline preserves the two legacy additive fixes: `tracked_printings.scope` and the PostgreSQL `card_oracle_profiles.mana_value NUMERIC(12,3)` precision correction. It does not drop or rewrite existing data.

## Adding a schema change

1. Update the SQLAlchemy model.
2. Add a new revision under `migrations/versions/`; never edit a revision after it has shipped.
3. Make data backfills safe to run on an empty database and safe to retry where practical.
4. Ensure schema objects required by a fresh install are represented in SQLAlchemy metadata. If a migration creates a database object that metadata cannot represent, add an explicit fresh-bootstrap path for that object.
5. Add tests for fresh bootstrap and adoption of an existing database, then run the full API test suite.

Do not add new table names to the pinned baseline list after the baseline has shipped. New tables belong in new revisions. New columns on existing tables must be added by a new revision; `create_all` does not alter existing tables.

## Rollback policy

The baseline revision has no downgrade because dropping the adopted schema would destroy user data. Later revisions should use reversible changes when a safe downgrade exists; otherwise document the forward-fix procedure.

## Daily forecast snapshots

The daily workflow stores the visible top-50 forecast shortlist after price and research collection. Each run is idempotent by UTC snapshot date, model version, and horizon. Each printing snapshot stores the selected finish, input watermark, compact feature values, and the full forecast payload, including the news overlay.

The shortlist is selected by absolute projected change, so it is a monitoring sample of the candidates shown to users—not an unbiased sample of the entire tracked universe. The existing walk-forward backtest remains the broader model evaluation. Snapshot rows are historical evidence and are not automatically deleted by the collector.

Bump `MARKET_FORECAST_MODEL_VERSION` whenever the price formula, feature definitions, news overlay, or forecast-selection policy changes. Do not overwrite an existing run to retrofit a new model version; a new version creates a separate daily series.
