"""The dashboard at /dashboard/: served without signing in, demo bar only in demo mode, and only
built files with plain names. A small fake build stands in for frontend/'s output, so these tests
do not need Node; the real build is checked by frontend/scripts/check-dist.mjs in CI."""

import json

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
