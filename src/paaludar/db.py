from collections.abc import Iterator
from typing import Literal

from cryptography.fernet import Fernet
from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


# Settings that let the app reach a paid or real service.
REAL_WORLD = ("sarvam_api_key", "exotel_api_key", "exotel_api_token", "exotel_allowed_numbers", "demo_ring_to",
              "public_base_url", "lyzr_api_key")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    # Where this runs. The image sets "production", so only an explicit setting makes it anything else.
    # It decides which settings are allowed (below) and whether the data may be reset (reset_guard.py).
    paaludar_env: Literal["development", "production", "demo", "staging"] = "development"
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
    call_audio_dir: str = "data/calls"  # per-call audio rendered before the phone rings, deleted after
    exotel_api_key: str = ""
    exotel_api_token: str = ""
    exotel_sid: str = ""
    exotel_subdomain: str = "api.exotel.com"
    exotel_caller_id: str = ""
    exotel_app_id: str = ""
    exotel_allowed_numbers: str = ""  # comma-separated; nothing else is ever dialled
    public_base_url: str = ""  # https tunnel to this server, for Exotel callbacks
    exotel_stream_token: str = ""  # if set, the Voicebot applet URL must carry ?token=<this>
    demo_ring_to: str = ""  # PAALUDAR_DEMO only: the test phone the dashboard's "Ring her real phone" rings
    lyzr_api_key: str = ""
    lyzr_intake_agent_id: str = ""  # printed by scripts/lyzr_agents.py
    lyzr_quality_agent_id: str = ""
    lyzr_reader_agent_id: str = ""
    lyzr_update_agent_id: str = ""
    # Who pays. "manual": the federation pays from its own bank or UPI app and records each payment here.
    # "simulated": nothing moves. Left empty it is manual on every real site; only demo and development pretend.
    payments: Literal["", "manual", "simulated"] = ""
    # Encrypts bank accounts and UPI IDs in the database (vault.py). Losing it loses them: every member
    # would have to give hers again. Keep a copy away from the server and away from the backups.
    account_key: str = ""
    # Sign-in. PAALUDAR_DEMO=1 adds one-click demo logins, the day picker and the on-screen call
    # player (whoever presses its keys answers as the member). Never set it for real members.
    paaludar_demo: bool = False
    cookie_secure: bool = False  # True behind https in production; plain http in dev and tests
    session_hours: int = 12
    api_docs: bool = True  # /docs and /openapi.json; turn off in production

    @property
    def pays_by_hand(self) -> bool:
        return (self.payments or ("simulated" if self.paaludar_env in ("demo", "development") else "manual")) == "manual"

    @property
    def calls_members(self) -> bool:
        """Whether members are phoned (or, on the demo, phoned on screen). Without calls the leader asks and
        records, members vote on her phone, and no page may promise a call."""
        return self.paaludar_demo or bool(self.exotel_api_key)

    @field_validator("account_key")
    @classmethod
    def _a_real_key(cls, v: str) -> str:
        for k in v.split(",") if v else []:
            try:
                Fernet(k.strip())
            except ValueError:  # never repeat the value: this message is logged
                raise ValueError("ACCOUNT_KEY must be 32 random bytes in URL-safe base64 (docs/deployment.md)") from None
        return v

    @model_validator(mode="after")
    def _fits_the_environment(self):
        """A deployed app with the wrong switches does not start."""
        if self.paaludar_env == "development":
            return self
        wrong = []
        if self.paaludar_demo != (self.paaludar_env == "demo"):
            wrong.append("PAALUDAR_DEMO must be 1 on demo and 0 everywhere else")
        if not self.cookie_secure:
            wrong.append("COOKIE_SECURE must be 1")
        if self.api_docs:
            wrong.append("API_DOCS must be 0")
        if self.paaludar_env != "demo" and not self.pays_by_hand:
            wrong.append("PAYMENTS=simulated would mark members paid when no money has moved")
        if self.paaludar_env != "demo" and not self.account_key:
            wrong.append("ACCOUNT_KEY must be set, to encrypt members' bank accounts")
        if self.paaludar_env == "demo":  # nothing on demo may call, message or bill anyone
            wrong += [f"{name.upper()} must be empty on demo" for name in REAL_WORLD if getattr(self, name)]
        if wrong:
            raise ValueError(f"PAALUDAR_ENV={self.paaludar_env}: " + "; ".join(wrong))
        return self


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
