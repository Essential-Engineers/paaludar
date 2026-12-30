"""Accounts are encrypted in the database, and everything that reads them still works."""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, text

from paaludar import disbursements, seed, vault
from paaludar.db import SessionLocal, Settings, engine, settings
from paaludar.models import Group, Member

SCRATCH = "paaludar_vault_test"


@pytest.fixture(scope="module", autouse=True)
def data():
    seed.seed()


def raw(sql: str, conn=None):
    if conn is not None:
        return conn.execute(text(sql)).mappings().all()
    with engine.connect() as c:
        return c.execute(text(sql)).mappings().all()


def test_the_tables_hold_no_account_in_the_open():
    rows = raw("SELECT upi_id, bank_account, bank_ifsc FROM members") + raw("SELECT bank_account, bank_ifsc FROM groups")
    held = [v for r in rows for v in r.values() if v]
    assert len(held) > 20 and all(v.startswith(vault.MARK) and "@" not in v and "SIMB" not in v for v in held)
    with SessionLocal() as s:
        assert s.get(Member, "SIM-SHG-01-M01").upi_id == "sim01@testupi"
        assert s.get(Group, "SIM-SHG-01").bank_ifsc == "SIMB0000001"


def test_one_account_typed_two_ways_has_one_tag_and_the_tag_follows_a_change():
    assert vault.tag(" Sim02@TestUPI", None, None) == vault.tag("sim02@testupi", None, None) != vault.tag("sim03@testupi", None, None)
    assert vault.tag(None, "123456789", "SBIN0001111") == vault.tag(None, " 123456789", "sbin0002222") != vault.tag(None, "123456789", "HDFC0001111")
    assert vault.tag(None, None, None) is None
    with SessionLocal() as s:
        a, b = s.get(Member, "SIM-SHG-01-M01"), s.get(Member, "SIM-SHG-01-M02")
        assert disbursements.shared_with(s, a) == []
        b.upi_id, b.bank_account = "SIM01@testupi", None
        s.flush()
        assert disbursements.shared_with(s, a) == [b]
        b.upi_id = None
        s.flush()
        assert b.account_tag is None and disbursements.shared_with(s, a) == []
        s.rollback()


def test_a_wrong_or_missing_key_stops_and_never_shows_the_encrypted_text_as_an_account(monkeypatch):
    for key in (Fernet.generate_key().decode(), ""):
        monkeypatch.setattr(settings, "account_key", key)
        with SessionLocal() as s, pytest.raises(RuntimeError, match="ACCOUNT_KEY"):
            s.get(Member, "SIM-SHG-01-M01")


def test_the_key_can_be_changed(monkeypatch):
    old, new = settings.account_key, Fernet.generate_key().decode()
    monkeypatch.setattr(settings, "account_key", f"{new},{old}")
    with engine.begin() as c:
        assert vault.reseal(c) > 20
    monkeypatch.setattr(settings, "account_key", new)  # the old one is gone
    with SessionLocal() as s:
        m = s.get(Member, "SIM-SHG-01-M01")
        assert m.upi_id == "sim01@testupi" and m.account_tag == vault.tag(m.upi_id, None, None)


def test_a_key_that_is_not_one_is_refused_without_repeating_it():
    with pytest.raises(ValueError, match="ACCOUNT_KEY must be") as e:
        Settings(_env_file=None, account_key="hunter2-hunter2")
    assert "hunter2" not in str(e.value)
    for env in ("production", "staging"):
        with pytest.raises(ValueError, match="ACCOUNT_KEY must be set"):
            Settings(_env_file=None, paaludar_env=env, paaludar_demo=False, cookie_secure=True, api_docs=False, account_key="")


def test_the_migration_encrypts_what_is_there_and_can_be_undone():
    server = settings.database_url.rsplit("/", 1)[0]
    with create_engine(f"{server}/postgres", isolation_level="AUTOCOMMIT").connect() as c:
        c.execute(text(f"DROP DATABASE IF EXISTS {SCRATCH} WITH (FORCE)"))
        c.execute(text(f"CREATE DATABASE {SCRATCH}"))
    cfg = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", f"{server}/{SCRATCH}")
    scratch, look = create_engine(f"{server}/{SCRATCH}"), "SELECT * FROM members ORDER BY id"
    try:
        command.upgrade(cfg, "12db8a8ba21c")
        with scratch.begin() as c:
            c.execute(text("INSERT INTO federations (id, name) VALUES ('F', 'F')"))
            c.execute(text("INSERT INTO groups (id, federation_id, name, village, pass_rate_bp, delivered_orders, bank_account, bank_ifsc) "
                           "VALUES ('G', 'F', 'G', 'V', 9000, 0, '770000000001', 'SBIN0000001')"))
            for i, upi in (("A", "'a@upi'"), ("B", "NULL")):
                c.execute(text("INSERT INTO members (id, group_id, name, phone, language, upi_id, pin_failures, declared_rate, reliability_bp) "
                               f"VALUES ('{i}', 'G', '{i}', '1', 'kn', {upi}, 0, 10, 9000)"))
            before = raw(look, c)
        command.upgrade(cfg, "head")
        with scratch.connect() as c:
            a, b = raw(look, c)
            assert vault.unseal(a["upi_id"]) == "a@upi" != a["upi_id"] and a["account_tag"] == vault.tag("a@upi", None, None)
            assert b["upi_id"] is None and b["account_tag"] is None
            assert vault.unseal(raw("SELECT bank_account FROM groups", c)[0]["bank_account"]) == "770000000001"
        command.downgrade(cfg, "12db8a8ba21c")
        with scratch.connect() as c:
            assert raw(look, c) == before
    finally:
        scratch.dispose()
