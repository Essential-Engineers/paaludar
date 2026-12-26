"""The dashboard at /dashboard/: served without signing in, demo bar only in demo mode, and only
built files with plain names. A small fake build stands in for frontend/'s output, so these tests
do not need Node; the real build is checked by frontend/scripts/check-dist.mjs in CI."""

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from paaludar.api import main
from paaludar.db import settings

INDEX = """<!doctype html><html><head><title>Paaludar</title>
  <script type="module" crossorigin src="/dashboard/assets/main-abc123.js"></script>
</head><body><div id="root"></div></body></html>"""


@pytest.fixture
def built(tmp_path, monkeypatch, real_auth):
    (tmp_path / "assets").mkdir()
    (tmp_path / ".vite").mkdir()
    (tmp_path / "index.html").write_text(INDEX)
    (tmp_path / "assets" / "main-abc123.js").write_text("console.log('app')")
    (tmp_path / "assets" / "main-abc123.css").write_text("body{}")
    (tmp_path / "assets" / "demo-def456.js").write_text("console.log('bar')")
    (tmp_path / ".vite" / "manifest.json").write_text(json.dumps(
        {"index.html": {"file": "assets/main-abc123.js"}, "src/demo/main.tsx": {"file": "assets/demo-def456.js"}}))
    monkeypatch.setattr(main, "APP_DIR", tmp_path)
    monkeypatch.setattr(settings, "paaludar_demo", False)
    return TestClient(main.app)


def test_the_page_and_its_files_need_no_sign_in(built):
    page = built.get("/dashboard/")
    assert page.status_code == 200 and "/dashboard/assets/main-abc123.js" in page.text
    assert page.headers["cache-control"] == "no-cache"
    js = built.get("/dashboard/assets/main-abc123.js")
    assert js.status_code == 200 and "javascript" in js.headers["content-type"]
    assert "immutable" in js.headers["cache-control"]
    assert "css" in built.get("/dashboard/assets/main-abc123.css").headers["content-type"]
    assert built.get("/dashboard", follow_redirects=False).headers["location"] == "/dashboard/"


def test_no_demo_code_outside_demo_mode(built):
    assert "demo" not in built.get("/dashboard/").text
    assert built.get("/dashboard/assets/demo-def456.js").status_code == 404


def test_the_demo_file_loads_in_demo_mode(built, monkeypatch):
    monkeypatch.setattr(settings, "paaludar_demo", True)
    page = built.get("/dashboard/").text
    assert page.index("/dashboard/assets/demo-def456.js") < page.index("/dashboard/assets/main-abc123.js")
    assert built.get("/dashboard/assets/demo-def456.js").status_code == 200


def test_only_built_files_with_plain_names(built):
    for path in ("/dashboard/assets/missing-000.js", "/dashboard/assets/main-abc123.txt", "/dashboard/assets/.vite",
                 "/dashboard/assets/..%2Findex.html", "/dashboard/assets/%2E%2E%2F.vite%2Fmanifest.json"):
        assert built.get(path).status_code == 404, path


def test_an_unbuilt_dashboard_says_so(tmp_path, monkeypatch, real_auth):
    monkeypatch.setattr(main, "APP_DIR", tmp_path / "missing")
    r = TestClient(main.app).get("/dashboard/")
    assert r.status_code == 503 and "npm run build" in r.text


def test_only_files_the_build_wrote_are_served(built, tmp_path):
    """The path served comes from a listing of assets/, never from the request: links, dotfiles and
    other file types in the folder are not served, and neither is anything outside it."""
    outside = tmp_path.parent / "secret.js"
    outside.write_text("secret")
    (tmp_path / "assets" / "link-000.js").symlink_to(outside)
    (tmp_path / "assets" / ".hidden.js").write_text("hidden")
    (tmp_path / "assets" / "notes.txt").write_text("notes")
    (tmp_path / "assets" / "sub.js").mkdir()
    for name in ("link-000.js", ".hidden.js", "notes.txt", "sub.js", "..%2F..%2Fsecret.js", "%2E%2E%2Findex.html"):
        r = built.get(f"/dashboard/assets/{name}")
        assert r.status_code == 404 and "secret" not in r.text, name
    assert built.get("/dashboard/assets/main-abc123.js").status_code == 200


def test_a_long_or_odd_name_is_refused_quickly(built):
    """No pattern runs over the requested name, so a long one costs a dictionary lookup."""
    import time

    start = time.monotonic()
    for name in ("a" * 50_000 + ".js", "-" * 50_000 + "!", "main-abc123.js%00", "MAIN-ABC123.JS"):
        assert built.get(f"/dashboard/assets/{name}").status_code == 404
    assert time.monotonic() - start < 5


def test_no_built_assets_folder(tmp_path, monkeypatch, real_auth):
    (tmp_path / "index.html").write_text(INDEX)
    monkeypatch.setattr(main, "APP_DIR", tmp_path)
    assert TestClient(main.app).get("/dashboard/assets/main-abc123.js").status_code == 404


def test_every_page_uses_our_own_fonts(built):
    """The venue, or a village, may reach only this site: no page may ask another one for a font."""
    web = Path(main.__file__).parent.parent / "web"
    for page in ("landing.html", "buyer.html", "request.html"):
        html = (web / page).read_text()
        assert "googleapis" not in html and "gstatic" not in html
        for name in re.findall(r'/fonts/([\w.-]+)', html):
            r = built.get(f"/fonts/{name}")
            assert r.status_code == 200 and r.headers["content-type"] == "font/woff2", name
    for name in ("OFL.txt", "nothing.woff2", "..%2flanding.html"):
        assert built.get(f"/fonts/{name}").status_code == 404


def test_every_language_has_its_words(built):
    """The public pages fetch one file per language; the demo's words are served only in demo mode."""
    script = built.get("/i18n/i18n.js")
    assert script.status_code == 200 and "javascript" in script.headers["content-type"]
    codes = set(re.findall(r'\["([a-z]{2})", "', script.text)) - {"en"}
    assert len(codes) == 11
    for code in codes:
        assert built.get(f"/i18n/site.{code}.json").json()["Sign in"], code
        assert built.get(f"/i18n/demo.{code}.json").status_code == 404
    for name in ("app.hi.json", "i18n.d.ts", "..%2flanding.html"):
        assert built.get(f"/i18n/{name}").status_code == 404
