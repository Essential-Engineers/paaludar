"""Making the first admin never exposes a password: not in output, errors, arguments or the event log."""

import getpass
import importlib.util
import io
import subprocess
import sys
import warnings
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from paaludar import seed
from paaludar.api.main import app
from paaludar.core import password
from paaludar.db import SessionLocal, settings
from paaludar.models import Event, User

SCRIPTS = Path(__file__).parents[1] / "scripts"
SECRET = "correct-horse-battery-staple"
WHO = ["Asha", "98222", "22222"]
PHONE = "+919822222222"


def script(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def fresh():
    seed.seed()


def admin() -> User | None:
    with SessionLocal() as s:
        return s.scalars(select(User).where(User.phone == PHONE)).first()


def typed(monkeypatch, *answers):
    left = iter(answers)
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": next(left))


def test_a_hash_on_stdin_makes_an_admin_who_must_change_the_password(monkeypatch, capsys, real_auth):
    stored = password.hash_password(SECRET)
    monkeypatch.setattr(sys, "stdin", io.StringIO(stored + "\n"))
    capsys.readouterr()
    script("create_admin").main(["--password-hash-stdin", *WHO])
    out = capsys.readouterr()
    assert out.out == f"admin Asha can sign in as {PHONE}\n" and out.err == ""
    with SessionLocal() as s:
        log = " ".join(str(e.payload) for e in s.scalars(select(Event)))
    assert SECRET not in log and stored not in log

    c = TestClient(app)
    r = c.post("/auth/login", json={"phone": PHONE, "password": SECRET})
    assert r.status_code == 200 and r.json()["user"]["must_change_password"]
    assert c.get("/groups").status_code == 403  # nothing else until it is changed


@pytest.mark.parametrize("sent", [SECRET, "", f"pbkdf2_sha256$1${'0' * 32}${'0' * 64}", f"x{password.DUMMY}"])
def test_anything_but_a_full_strength_hash_is_refused_and_not_repeated(monkeypatch, capsys, sent):
    monkeypatch.setattr(sys, "stdin", io.StringIO(sent))
    capsys.readouterr()
    with pytest.raises(SystemExit) as e:
        script("create_admin").main(["--password-hash-stdin", *WHO])
    out = capsys.readouterr()
    assert not sent or sent not in out.out + out.err + str(e.value)
    assert admin() is None


@pytest.mark.parametrize("args", [["--password", SECRET], [f"--password={SECRET}"], ["--one-time"],
                                  [f"--password-hash-stdin={SECRET}"]])
def test_no_argument_takes_a_password_or_repeats_one(capsys, args):
    capsys.readouterr()
    with pytest.raises(SystemExit) as e:
        script("create_admin").main([*WHO, *args])
    out = capsys.readouterr()
    assert e.value.code == 2 and SECRET not in out.out + out.err
    assert admin() is None


def test_at_a_terminal_the_password_is_asked_for_and_not_shown(monkeypatch, capsys):
    typed(monkeypatch, SECRET, SECRET)
    capsys.readouterr()
    script("create_admin").main(WHO)
    out = capsys.readouterr()
    assert SECRET not in out.out + out.err
    assert password.check(SECRET, admin().password_hash) and not admin().must_change_password


@pytest.mark.parametrize("name,args", [("create_admin", WHO), ("hash_password", [])])
def test_without_a_terminal_a_password_is_not_read_in_the_open(name, args):
    r = subprocess.run([sys.executable, SCRIPTS / f"{name}.py", *args], input=f"{SECRET}\n{SECRET}\n", text=True,
                       capture_output=True, start_new_session=True, timeout=60,  # a new session has no /dev/tty
                       env={"DATABASE_URL": settings.database_url})
    assert r.returncode == 1 and "no terminal" in r.stderr
    assert SECRET not in r.stdout + r.stderr
    assert admin() is None


def test_the_hash_script_prints_only_a_hash(monkeypatch, capsys):
    typed(monkeypatch, SECRET, SECRET)
    capsys.readouterr()
    script("hash_password").main()
    out = capsys.readouterr()
    assert password.is_hash(out.out.strip()) and password.check(SECRET, out.out.strip())
    assert SECRET not in out.out + out.err


@pytest.mark.parametrize("answers", [("short-but-secret", "different-second-one"), ("fifteen-letters", "fifteen-letters")])
def test_a_refused_password_is_not_repeated(monkeypatch, capsys, answers):
    typed(monkeypatch, *answers)
    capsys.readouterr()
    with pytest.raises(SystemExit) as e:
        script("hash_password").main()
    out = capsys.readouterr()
    assert not any(a in out.out + out.err + str(e.value) for a in answers)


def test_getpass_may_not_fall_back_to_showing_it(monkeypatch):
    def fallback(prompt=""):
        warnings.warn("Can not control echo on the terminal.", getpass.GetPassWarning, stacklevel=2)
        return SECRET
    monkeypatch.setattr(getpass, "getpass", fallback)
    with pytest.raises(ValueError, match="no terminal"):
        password.ask()
