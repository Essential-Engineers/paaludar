"""The Alembic migrations build exactly the schema the models describe, trigger included."""

from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, text

from paaludar import models  # noqa: F401
from paaludar.db import Base, settings

SCRATCH = "paaludar_migrations_test"


def test_migrations_match_the_models():
    server = settings.database_url.rsplit("/", 1)[0]
    with create_engine(f"{server}/postgres", isolation_level="AUTOCOMMIT").connect() as c:
        c.execute(text(f"DROP DATABASE IF EXISTS {SCRATCH} WITH (FORCE)"))
        c.execute(text(f"CREATE DATABASE {SCRATCH}"))
    url = f"{server}/{SCRATCH}"
    cfg = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    engine = create_engine(url)
    try:
        with engine.connect() as c:
            assert compare_metadata(MigrationContext.configure(c), Base.metadata) == []
            assert c.execute(text("SELECT count(*) FROM pg_trigger WHERE tgname = 'events_no_change'")).scalar() == 1
    finally:
        engine.dispose()
