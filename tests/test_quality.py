"""The photo check with a fake Lyzr agent: the model lists differences, never a verdict; a made-up
measurement is dropped; when Lyzr is down the photo still reaches the leader."""

from pathlib import Path

import pytest

from paaludar import lyzr, production, quality
from paaludar.db import settings


class Fake:
    def __init__(self, out):
        self.out, self.uploads, self.asks = out, [], []

    def upload_image(self, path: Path) -> str:
        self.uploads.append(path.name)
        return f"asset-{len(self.uploads)}"

    def ask(self, agent_id, message, assets=None):
        self.asks.append((message, assets))
        if isinstance(self.out, Exception):
            raise self.out
        return self.out


@pytest.fixture
def photos(tmp_path):
    quality._samples.clear()
    for n in ("sample.jpg", "piece.jpg", "piece2.jpg"):
        (tmp_path / n).write_bytes(b"x")
    return tmp_path


def check(out, photos, spec=None, piece="piece.jpg"):
    fake = Fake(out)
    ch = quality.LyzrChecker(agent=fake, agent_id="q")
    return ch, fake, ch.compare(photos / "sample.jpg", photos / piece, spec or {"size": "14 x 16 inch"})


def test_differences_reach_the_leader_and_the_sample_goes_first(photos):
    out = {"differences": [{"area": "print", "detail": "The logo is missing."}], "photo_quality_problem": ""}
    ch, fake, flags = check(out, photos)
    assert flags == [{"area": "print", "detail": "The logo is missing."}] and ch.name == "lyzr:gpt-4o-mini"
    assert fake.uploads == ["sample.jpg", "piece.jpg"] and fake.asks[0][1] == ["asset-1", "asset-2"]
    assert "size: 14 x 16 inch" in fake.asks[0][0]
    _, fake, _ = check(out, photos, piece="piece2.jpg")
    assert fake.uploads == ["piece2.jpg"]  # the sample was uploaded once


def test_a_measurement_the_model_made_up_is_dropped(photos):
    out = {"differences": [{"area": "handle", "detail": "The handle is 3 cm shorter."},
                           {"area": "size", "detail": "Smaller than the 14 x 16 inch spec."}],
           "photo_quality_problem": "too dark"}
    _, _, flags = check(out, photos)
    details = [f["detail"] for f in flags]
    assert "Smaller than the 14 x 16 inch spec." in details and not any("3 cm" in d for d in details)
    assert any("1 more difference(s) gave a measurement" in d for d in details)
    assert any(f["area"] == "photo" and "too dark" in f["detail"] for f in flags)


def test_nothing_found_is_not_a_pass(photos):
    _, _, flags = check({"differences": [], "photo_quality_problem": ""}, photos)
    assert flags == [{"area": "all", "detail": "No visible difference from the sample. Check by hand before passing."}]


def test_when_lyzr_is_down_the_leader_compares_by_eye(photos):
    ch, _, flags = check(lyzr.LyzrError("lyzr /v3/inference/chat/: HTTP 502"), photos)
    assert ch.name == "manual" and "could not run" in flags[0]["detail"]


def test_the_checker_is_manual_until_an_agent_is_set(monkeypatch):
    assert isinstance(quality.checker(), production.ManualChecker)  # conftest blanks the ids
    monkeypatch.setattr(settings, "lyzr_quality_agent_id", "q")
    monkeypatch.setattr(settings, "lyzr_api_key", "k")
    assert isinstance(quality.checker(), quality.LyzrChecker)
