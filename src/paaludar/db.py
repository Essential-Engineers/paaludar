from collections.abc import Iterator

from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = "postgresql+psycopg://paaludar:paaludar@127.0.0.1:5442/paaludar"
    upload_dir: str = "data/uploads"
    sarvam_api_key: str = ""
    sarvam_stt_model: str = "saaras:v4"
    sarvam_tts_model: str = "bulbul:v3"
    sarvam_speaker_kn: str = "kavitha"
    sarvam_speaker_hi: str = "priya"
    sarvam_speaker_en: str = "priya"
    sarvam_sample_rate: int = 8000  # phone quality
    tts_cache_dir: str = "data/tts_cache"


settings = Settings()
engine = create_engine(settings.database_url)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


# The event log is append-only at the database level, not just in application code.
APPEND_ONLY_SQL = """
CREATE OR REPLACE FUNCTION events_append_only() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'events table is append-only';
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS events_no_change ON events;
CREATE TRIGGER events_no_change BEFORE UPDATE OR DELETE OR TRUNCATE ON events
  FOR EACH STATEMENT EXECUTE FUNCTION events_append_only();
"""


def init_db(drop: bool = False) -> None:
    from . import models  # noqa: F401  registers tables

    if drop:
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS events CASCADE"))
        Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text(APPEND_ONLY_SQL))


def get_session() -> Iterator[Session]:
    with SessionLocal() as s:
        yield s
