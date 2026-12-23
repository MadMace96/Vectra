import os
from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker


class Base(DeclarativeBase):
    pass


def database_url() -> str:
    url = os.getenv("DATABASE_URL", "sqlite:///./vectra.db")
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+psycopg://", 1)
    elif url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


_engine = None
_SessionLocal = None


def get_engine():
    global _engine, _SessionLocal
    if _engine is None:
        url = database_url()
        options = {"pool_pre_ping": True}
        if url.startswith("sqlite"):
            options["connect_args"] = {"check_same_thread": False}
        _engine = create_engine(url, **options)
        _SessionLocal = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
    return _engine


def get_session_factory():
    get_engine()
    return _SessionLocal


def initialize_database() -> None:
    # Import every model module before Alembic evaluates target_metadata.
    from app import models, competitive_models, card_intelligence_models, market_driver_models, portfolio_models  # noqa: F401
    from alembic import command
    from alembic.config import Config

    engine = get_engine()
    api_dir = Path(__file__).resolve().parents[1]
    config = Config(str(api_dir / "alembic.ini"))

    # Multiple API replicas may start together. A session-level PostgreSQL
    # advisory lock makes schema upgrades single-owner without another service.
    with engine.connect() as connection:
        is_postgres = engine.dialect.name == "postgresql"
        if is_postgres:
            connection.execute(text("SELECT pg_advisory_lock(72134721)"))
            connection.commit()
        try:
            config.attributes["connection"] = connection
            existing_tables = set(inspect(connection).get_table_names())
            app_tables = set(Base.metadata.tables)
            has_app_tables = bool(existing_tables & app_tables)
            has_migration_ledger = "alembic_version" in existing_tables

            if not has_app_tables and not has_migration_ledger:
                # A genuinely fresh database can be bootstrapped directly from
                # current metadata, then stamped at the current revision. This
                # avoids replaying historical DDL against already-current tables.
                Base.metadata.create_all(bind=connection)
                if connection.in_transaction():
                    connection.commit()
                command.stamp(config, "head")
            else:
                if not has_migration_ledger:
                    # Adopt existing installations using a pinned table list.
                    # Future model tables are intentionally left to their own
                    # incremental Alembic revisions.
                    baseline_table_names = (
                        "tracked_printings",
                        "price_observations",
                        "cardbase_import_jobs",
                        "cardbase_import_states",
                        "external_price_observations",
                        "market_news_events",
                        "market_ingestion_runs",
                        "competitive_events",
                        "competitive_decks",
                        "competitive_deck_cards",
                        "card_oracle_profiles",
                        "card_printing_profiles",
                        "card_oracle_snapshots",
                        "card_collectible_profiles",
                        "card_cultural_signals",
                        "card_market_driver_observations",
                    )
                    baseline_tables = [Base.metadata.tables[name] for name in baseline_table_names]
                    Base.metadata.create_all(bind=connection, tables=baseline_tables)
                    if connection.in_transaction():
                        connection.commit()
                command.upgrade(config, "head")

            if connection.in_transaction():
                connection.commit()
        except Exception:
            if connection.in_transaction():
                connection.rollback()
            raise
        finally:
            if is_postgres:
                connection.execute(text("SELECT pg_advisory_unlock(72134721)"))
                connection.commit()


def get_db():
    factory = get_session_factory()
    db = factory()
    try:
        yield db
    finally:
        db.close()
