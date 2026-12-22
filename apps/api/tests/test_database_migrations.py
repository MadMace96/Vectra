import unittest
from pathlib import Path
from datetime import datetime, timezone
from unittest.mock import patch

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import Column, Integer, Table, create_engine, inspect, text

from app.database import Base, initialize_database


class DatabaseMigrationTests(unittest.TestCase):
    def test_fresh_database_is_created_and_versioned_idempotently(self):
        engine = create_engine("sqlite:///:memory:")
        try:
            with patch("app.database.get_engine", return_value=engine):
                initialize_database()
                with engine.connect() as connection:
                    first_version = connection.execute(
                        text("SELECT version_num FROM alembic_version")
                    ).scalar_one()
                initialize_database()
                with engine.connect() as connection:
                    second_version = connection.execute(
                        text("SELECT version_num FROM alembic_version")
                    ).scalar_one()

            config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
            current_head = ScriptDirectory.from_config(config).get_current_head()
            self.assertEqual(first_version, current_head)
            self.assertEqual(second_version, first_version)
            self.assertIn("external_price_observations", inspect(engine).get_table_names())
            self.assertIn(
                "scope",
                {column["name"] for column in inspect(engine).get_columns("tracked_printings")},
            )
        finally:
            engine.dispose()

    def test_baseline_adds_legacy_scope_column_without_losing_existing_rows(self):
        engine = create_engine("sqlite:///:memory:")
        created = datetime(2026, 12, 1, tzinfo=timezone.utc).isoformat()
        future_table = Table(
            "future_revision_table",
            Base.metadata,
            Column("id", Integer, primary_key=True),
        )
        try:
            with engine.begin() as connection:
                connection.execute(text("""
                    CREATE TABLE tracked_printings (
                        scryfall_id VARCHAR(36) PRIMARY KEY NOT NULL,
                        name VARCHAR(300) NOT NULL,
                        set_code VARCHAR(20),
                        collector_number VARCHAR(40),
                        active BOOLEAN NOT NULL,
                        created_at DATETIME NOT NULL,
                        last_seen_at DATETIME NOT NULL
                    )
                """))
                connection.execute(text("""
                    INSERT INTO tracked_printings
                    (scryfall_id, name, active, created_at, last_seen_at)
                    VALUES
                    ('00000000-0000-0000-0000-000000000001', 'Legacy Card', 1, :created, :created)
                """), {"created": created})

            with patch("app.database.get_engine", return_value=engine):
                initialize_database()

            with engine.connect() as connection:
                row = connection.execute(text(
                    "SELECT name, scope FROM tracked_printings WHERE scryfall_id = :id"
                ), {"id": "00000000-0000-0000-0000-000000000001"}).one()

            self.assertEqual(row.name, "Legacy Card")
            self.assertEqual(row.scope, "user")
            self.assertIn(
                "ix_tracked_printings_scope",
                {index["name"] for index in inspect(engine).get_indexes("tracked_printings")},
            )
            migrated_tables = set(inspect(engine).get_table_names())
            self.assertNotIn("future_revision_table", migrated_tables)
            self.assertIn("forecast_snapshot_runs", migrated_tables)
            self.assertIn("forecast_snapshots", migrated_tables)
            self.assertIn("forecast_snapshot_runs", migrated_tables)
            self.assertIn("forecast_snapshots", migrated_tables)
        finally:
            Base.metadata.remove(future_table)
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
