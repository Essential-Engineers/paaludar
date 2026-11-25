"""Calls Sarvam and spends credits (about 10 requests). Opt-in:

  PAALUDAR_LIVE_SPEECH=1 uv run pytest tests/test_speech_live.py
"""

import io
import os
import wave

import pytest

from paaludar import speech
from paaludar.db import settings
from paaludar.ivr import dialog, numbers

pytestmark = pytest.mark.skipif(os.environ.get("PAALUDAR_LIVE_SPEECH") != "1", reason="set PAALUDAR_LIVE_SPEECH=1")


@pytest.mark.parametrize("lang,text,n", [
    ("kn", "ಇವತ್ತು {} ಮಾಡಿದೆ.", 18), ("kn", "ಇವತ್ತು {} ಮಾಡಿದೆ.", 2496), ("hi", "आज {} बनाए.", 212),
])
def test_count_round_trip(lang, text, n):
    heard = speech.hear(speech.speak(text.format(n), lang), lang)
    assert numbers.parse(heard) == n, heard


def test_yes_in_kannada():
    assert dialog._key(None, speech.hear(speech.speak("ಹೌದು, ಸರಿ ಇದೆ.", "kn"), "kn")) == "1"


def test_audio_is_phone_quality():
    with wave.open(io.BytesIO(speech.speak("ನಮಸ್ಕಾರ", "kn"))) as w:
        assert w.getframerate() == settings.sarvam_sample_rate


def test_unknown_language_fails_before_any_request():
    with pytest.raises(speech.UnsupportedLanguage):
        speech.speak("vanakkam", "ta")
