"""Read-only PostgreSQL storage audit for Railway's API service.

Run inside the API service environment with DATABASE_URL configured:
    python -m scripts.storage_audit

This script never changes rows, indexes, settings, or vacuum state. Row counts
are PostgreSQL statistics estimates; relation sizes are measured directly.
"""
from __future__ import annotations

import json

from sqlalchemy import text

from app.database import get_engine


DATABASE_SIZE_SQL = text("""
    SELECT
        current_database() AS database_name,
        pg_database_size(current_database()) AS database_bytes,
        pg_size_pretty(pg_database_size(current_database())) AS database_pretty
""")

TABLE_SIZE_SQL = text("""
    SELECT
        schemaname AS schema_name,
        relname AS table_name,
        n_live_tup AS estimated_live_rows,
        n_dead_tup AS estimated_dead_rows,
        pg_relation_size(relid) AS table_bytes,
        pg_indexes_size(relid) AS index_bytes,
        pg_total_relation_size(relid) AS total_bytes,
        pg_size_pretty(pg_total_relation_size(relid)) AS total_pretty,
        last_vacuum,
        last_autovacuum,
        last_analyze,
        last_autoanalyze
    FROM pg_stat_user_tables
    ORDER BY pg_total_relation_size(relid) DESC
    LIMIT 30
""")


def main() -> int:
    engine = get_engine()
    with engine.connect() as connection:
        database = dict(connection.execute(DATABASE_SIZE_SQL).mappings().one())
        tables = [
            dict(row)
            for row in connection.execute(TABLE_SIZE_SQL).mappings().all()
        ]
    print(json.dumps({
        "database": database,
        "largest_tables": tables,
        "note": (
            "Relation sizes are measured; live/dead row counts are planner "
            "statistics estimates, not exact COUNT(*) results."
        ),
    }, default=str, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
