"""Which switches each environment allows, and that only a local or demo database can ever be wiped."""

import time
from contextlib import nullcontext
from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine

from paaludar import demo_reader, intake, lyzr, reset_guard, seed
from paaludar.db import REAL_WORLD, Settings, engine, settings
from paaludar.db import SessionLocal

KEY = "dGVzdHMgb25seSwgbm90IGEgc2VjcmV0LCAzMmJ5dGU="
GOOD = {"cookie_secure": True, "api_docs": False, "account_key": KEY}
BLANK = dict.fromkeys(REAL_WORLD, "")
UPLOADS = "/app/data/demo/uploads"


def make(env: str, **kw) -> Settings:
    return Settings(_env_file=None, paaludar_env=env, **{**GOOD, **BLANK, "paaludar_demo": env == "demo", **kw})


@pytest.mark.parametrize("env", ["production", "staging", "demo"])
@pytest.mark.parametrize("wrong", [{"cookie_secure": False}, {"api_docs": True}, "flip the demo flag"])
def test_a_deployed_app_does_not_start_with_the_wrong_switches(env, wrong):
    make(env)
    with pytest.raises(ValueError, match=f"PAALUDAR_ENV={env}"):
        make(env, **(wrong if isinstance(wrong, dict) else {"paaludar_demo": env != "demo"}))


@pytest.mark.parametrize("name", REAL_WORLD)
def test_demo_does_not_start_with_a_real_service_configured(name):
    with pytest.raises(ValueError, match=name.upper()):
        make("demo", **{name: "x"})
    make("production", **{name: "x"})


class FakeEngine:
    """A database that says who and what it is."""

    def __init__(self, db="paaludar_demo", role="paaludar_demo", superuser=False, real=0, host="db"):
        self.url, self.who, self.real = SimpleNamespace(host=host), (db, role, superuser), real

    def connect(self):
        return nullcontext(self)

    def execute(self, q):
        q = str(q)
        if "current_database" in q:
            return SimpleNamespace(one=lambda: self.who)
        return SimpleNamespace(scalar=lambda: "federations" if "to_regclass" in q else self.real)


def test_health_says_how_old_the_last_copy_off_the_server_is(monkeypatch, tmp_path):
    from paaludar.api.main import healthz
    ask = lambda: healthz(SimpleNamespace(execute=lambda q: None))  # noqa: E731
    assert ask() == {"ok": True}  # only production has the nightly backup
    monkeypatch.setattr(settings, "paaludar_env", "production")
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads"))
    assert ask() == {"ok": True, "backup_hours": None}
    (tmp_path / "last-backup").write_text(f"{int(time.time()) - 5 * 3600 - 60}\n")
    assert ask()["backup_hours"] == 5


def test_the_demo_itself_can_be_reset():
    reset_guard.check(make("demo", upload_dir=UPLOADS), FakeEngine())


@pytest.mark.parametrize("what", [
    {"db": "paaludar"}, {"db": "paaludar_staging"}, {"role": "paaludar"}, {"role": "postgres"}, {"superuser": True}, {"real": 1}])
def test_demo_settings_pointed_at_another_database_are_refused(what):
    with pytest.raises(reset_guard.ResetRefused):
        reset_guard.check(make("demo", upload_dir=UPLOADS), FakeEngine(**what))


@pytest.mark.parametrize("folder", ["data/uploads", "/app/data/uploads", "/app/data/demo", "/app/data/demo/../uploads"])
def test_demo_settings_pointed_at_another_upload_folder_are_refused(folder):
    with pytest.raises(reset_guard.ResetRefused, match="UPLOAD_DIR"):
        reset_guard.check(make("demo", upload_dir=folder), FakeEngine())


@pytest.mark.parametrize("env", ["production", "staging"])
def test_production_and_staging_are_never_reset(env):
    with pytest.raises(reset_guard.ResetRefused, match="never reset"):
        reset_guard.check(make(env, upload_dir=UPLOADS), FakeEngine(host="127.0.0.1"))


def test_development_only_resets_a_database_on_this_machine():
    dev = Settings(_env_file=None)
    reset_guard.check(dev, create_engine("postgresql+psycopg://x:x@127.0.0.1/x"))
    with pytest.raises(reset_guard.ResetRefused, match="this machine"):
        reset_guard.check(dev, create_engine("postgresql+psycopg://x:x@db.example.com/x"))


def test_a_refused_seed_drops_nothing(monkeypatch):
    seed.seed()
    monkeypatch.setattr(settings, "paaludar_env", "production")
    with pytest.raises(reset_guard.ResetRefused):
        seed.seed()
    with engine.connect() as c:
        assert c.exec_driver_sql("SELECT count(*) FROM members").scalar() == 48


def test_clearing_uploads_touches_only_the_demo(tmp_path):
    (tmp_path / "1").mkdir()
    (tmp_path / "1" / "a.jpg").write_bytes(b"x")
    reset_guard.clear_uploads(make("staging", upload_dir=str(tmp_path)))
    assert (tmp_path / "1" / "a.jpg").exists()
    reset_guard.clear_uploads(make("demo", upload_dir=str(tmp_path)))
    assert list(tmp_path.iterdir()) == []


ORDER = """Buyer: Simulated Cooperative Stores
Product: cloth bag
Quantity: 2,000 pcs
Price per piece: Rs 52
Material per piece: Rs 18.50
Other costs: Rs 6,000
Delivery by: 19 January 2027
Size: 14 x 16 inch"""


@pytest.fixture
def on_demo(monkeypatch):
    seed.seed()
    monkeypatch.setattr(settings, "paaludar_env", "demo")

    def refuse(*a, **k):
        raise AssertionError("the demo tried to reach Lyzr")
    monkeypatch.setattr(lyzr, "client", refuse)


def test_the_demo_reads_an_order_without_an_ai_service(on_demo):
    with SessionLocal() as s:
        r = intake.read_order(s, "SIM-CLF-01", ORDER, "text", date(2026, 12, 22))
        assert r["ready"], r["to_check"]
        d = r["draft"]
        assert (d["quantity"], d["price_per_piece"], d["material_per_piece"], d["overhead_total"], d["due"]) == \
            (2000, 5200, 1850, 600_000, "2027-01-19")
        assert d["spec"] == {"size": "14 x 16 inch"}
        assert r["checker"] == demo_reader.NAME and "Simulated" in r["notes"]
        # an order without labels is left for her to fill in, not guessed
        r = intake.read_order(s, "SIM-CLF-01", "please make us some bags", "text", date(2026, 12, 22))
        assert not r["ready"] and r["draft"]["quantity"] is None


@pytest.mark.parametrize("kind", ["voice", "photo"])
def test_the_demo_sends_no_voice_note_or_photo_out(on_demo, kind):
    with SessionLocal() as s, pytest.raises(lyzr.LyzrError, match="pasted text only"):
        intake.can_read(s, "SIM-CLF-01", kind)


def test_no_page_promises_a_call_on_a_site_that_makes_none(monkeypatch):
    from paaludar.api import main
    monkeypatch.setattr(main.buyer_requests, "is_open", lambda s: True)
    monkeypatch.setattr(settings, "paaludar_demo", False)
    monkeypatch.setattr(settings, "exotel_api_key", "")
    page = main.landing_page(None)
    assert "A member needs no app" in page and "phone call" not in page and "on a call" not in page and "Her calls" not in page
    monkeypatch.setattr(settings, "exotel_api_key", "x")
    page = main.landing_page(None)
    assert "A phone call is all a member needs" in page and "A member needs no app" not in page
