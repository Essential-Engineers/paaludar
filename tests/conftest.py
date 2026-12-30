import os

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://paaludar:paaludar@127.0.0.1:5442/paaludar_test")

os.environ.setdefault("ACCOUNT_KEY", "dGVzdHMgb25seSwgbm90IGEgc2VjcmV0LCAzMmJ5dGU=")  # a fixed key for tests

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



@pytest.fixture(autouse=True, scope="session")
def orders_without_checks():
    """Most tests are about something else, so their orders skip the material and the checks on the work, as
    orders from before those steps do. tests/test_materials.py asks for them ("checked": True)."""
    from paaludar import inspection

    inspection.FOR_NEW_ORDERS = False
    yield
    inspection.FOR_NEW_ORDERS = True


@pytest.fixture(autouse=True, scope="session")
def trusted_api():
    """Most tests drive the API as the actors their requests name, as before sign-in existed.
    tests/test_auth.py switches this off (real_auth) to go through sign-in, roles and scope."""
    from paaludar.api.access import guard, trusted_guard
    from paaludar.api.main import app

    app.dependency_overrides[guard] = trusted_guard
    yield
    app.dependency_overrides.pop(guard, None)


@pytest.fixture(scope="module")
def real_auth(trusted_api):
    from paaludar.api.access import guard, trusted_guard
    from paaludar.api.main import app

    app.dependency_overrides.pop(guard, None)
    yield
    app.dependency_overrides[guard] = trusted_guard
