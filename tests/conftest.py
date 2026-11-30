import os

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://paaludar:paaludar@127.0.0.1:5442/paaludar_test")

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def no_lyzr(monkeypatch):
    """No test reaches Lyzr (it spends credits); tests hand intake a fake agent instead."""
    from paaludar import lyzr

    def refuse(*a, **k):
        raise AssertionError("a test tried to call Lyzr")
    monkeypatch.setattr(lyzr.Lyzr, "_call", refuse)
    from paaludar.db import settings
    for name in ("lyzr_intake_agent_id", "lyzr_reader_agent_id", "lyzr_quality_agent_id", "lyzr_update_agent_id"):
        monkeypatch.setattr(settings, name, "")  # .env has real ids; a test that wants an agent sets one
