"""May this database be wiped and reseeded? seed() drops every table, so it asks here first.

Only two places say yes: a developer's own machine (database on this host), and the demo, where the
environment, the database, the role and the upload folder must all be the demo's. Everything else is
refused, including a check that cannot be made. The target is never taken from a request or argument.
"""

import shutil
from pathlib import Path

from sqlalchemy import Engine, text

from .db import Settings

DEMO_NAME = "paaludar_demo"  # the demo's database and its role
DEMO_DATA = Path("/app/data/demo")  # the demo's files live under here
LOCAL = {"127.0.0.1", "localhost", "::1"}


class ResetRefused(RuntimeError):
    pass


def check(settings: Settings, engine: Engine) -> None:
    """Raises ResetRefused unless this database may be wiped."""
    env = settings.paaludar_env
    if env == "development":
        if engine.url.host not in LOCAL:
            raise ResetRefused(f"development may only reset a database on this machine, not {engine.url.host!r}")
        return
    if env != "demo":
        raise ResetRefused(f"PAALUDAR_ENV={env}: this data is never reset")
    if not settings.paaludar_demo:
        raise ResetRefused("PAALUDAR_DEMO is not 1")
    uploads = Path(settings.upload_dir).resolve()
    if uploads == DEMO_DATA or not uploads.is_relative_to(DEMO_DATA):
        raise ResetRefused(f"UPLOAD_DIR must be a folder under {DEMO_DATA}")
    with engine.connect() as c:
        db, role, superuser = c.execute(text(
            "SELECT current_database(), current_user, (SELECT rolsuper FROM pg_roles WHERE rolname = current_user)")).one()
        if (db, role) != (DEMO_NAME, DEMO_NAME):
            raise ResetRefused(f"connected to database {db!r} as {role!r}, not {DEMO_NAME!r}")
        if superuser:
            raise ResetRefused("the demo role must not be a superuser")
        if c.execute(text("SELECT to_regclass('federations')")).scalar() is not None:
            real = c.execute(text("SELECT count(*) FROM federations WHERE id NOT LIKE 'SIM-%'")).scalar()
            if real:
                raise ResetRefused(f"{real} federation(s) here are not simulated")


def clear_uploads(settings: Settings) -> None:
    """Order numbers start again after a reset, so the demo's old photos must not outlive it."""
    if settings.paaludar_env != "demo":
        return
    uploads = Path(settings.upload_dir)
    for item in uploads.iterdir() if uploads.is_dir() else ():
        shutil.rmtree(item) if item.is_dir() and not item.is_symlink() else item.unlink()
