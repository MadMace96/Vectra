import os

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
    from app import models, competitive_models, card_intelligence_models, market_driver_models  # noqa: F401

    engine = get_engine()
    Base.metadata.create_all(bind=engine)
    # Lightweight additive migration for existing installations. create_all()
    # creates new tables but intentionally does not add columns to old tables.
    columns = {column["name"] for column in inspect(engine).get_columns("tracked_printings")}
    if "scope" not in columns:
        with engine.begin() as connection:
            connection.execute(text(
                "ALTER TABLE tracked_printings ADD COLUMN scope VARCHAR(20) NOT NULL DEFAULT 'user'"
            ))
    if engine.dialect.name == "postgresql":
        oracle_columns = {column["name"]: column for column in inspect(engine).get_columns("card_oracle_profiles")}
        mana_value_type = oracle_columns.get("mana_value", {}).get("type")
        if getattr(mana_value_type, "precision", None) == 8 and getattr(mana_value_type, "scale", None) == 3:
            with engine.begin() as connection:
                connection.execute(text(
                    "ALTER TABLE card_oracle_profiles ALTER COLUMN mana_value TYPE NUMERIC(12, 3)"
                ))
    with engine.begin() as connection:
        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_tracked_printings_scope ON tracked_printings (scope)"
        ))


def get_db():
    factory = get_session_factory()
    db = factory()
    try:
        yield db
    finally:
        db.close()
