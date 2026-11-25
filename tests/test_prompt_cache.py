import io
import wave

import pytest

from paaludar.ivr.scripts import PROMPTS, say
from paaludar.speech.prompt_cache import CachedSpeaker, fixed_sentences, join_wavs


def _wav(seconds: float, rate: int = 8000) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x01\x00" * int(seconds * rate))
    return out.getvalue()


class FakeTTS:
    name = "fake"

    def __init__(self):
        self.calls: list[str] = []

    def voice_id(self, lang):
        return f"fake/{lang}"

    def synthesize(self, text, lang):
        self.calls.append(text)
        return _wav(0.5)


@pytest.fixture
def speaker(tmp_path):
    return CachedSpeaker(FakeTTS(), tmp_path, fixed_sentences(PROMPTS))


def test_fixed_sentences_are_reused_and_personal_ones_never_stored(speaker, tmp_path):
    greeting = say("kn", "checkin_ask", name="Kavya", product="ಬಟ್ಟೆ ಚೀಲ")
    speaker.speak(greeting, "kn")
    first = list(speaker.tts.calls)
    # name + product go out as one fresh request; the three instruction sentences are cached
    assert len(first) == 4 and "Kavya" in first[0]
    speaker.speak(say("kn", "checkin_ask", name="Geetha", product="ಬಟ್ಟೆ ಚೀಲ"), "kn")
    assert len(speaker.tts.calls) == 5 and "Geetha" in speaker.tts.calls[-1]
    assert (speaker.hits, speaker.misses, speaker.fresh) == (3, 3, 2)
    assert len(list(tmp_path.rglob("*.wav"))) == 3  # nothing with a name in it


def test_numbers_are_spoken_fresh_as_words(speaker):
    speaker.speak(say("kn", "readback", n=18), "kn")
    speaker.speak(say("kn", "readback", n=19), "kn")
    fresh = [c for c in speaker.tts.calls if "ಎಂದು" in c]
    assert fresh == ["ನೀವು ಹದಿನೆಂಟು ಎಂದು ಹೇಳಿದಿರಿ.", "ನೀವು ಹತ್ತೊಂಬತ್ತು ಎಂದು ಹೇಳಿದಿರಿ."]
    assert speaker.hits == 1  # the "press 1 / press 2" menu


def test_text_not_from_a_template_is_never_cached(speaker, tmp_path):
    speaker.speak("ಇದು ಹೊಸ ಸಂದೇಶ. ಇನ್ನೊಂದು ವಾಕ್ಯ.", "kn")
    assert speaker.hits == speaker.misses == 0 and not list(tmp_path.rglob("*.wav"))


def test_join_adds_short_gaps():
    with wave.open(io.BytesIO(join_wavs([_wav(0.5), _wav(0.5)]))) as w:
        assert abs(w.getnframes() / w.getframerate() - 1.15) < 0.01
