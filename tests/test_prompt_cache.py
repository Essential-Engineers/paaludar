import io
import wave

import pytest

from paaludar.ivr.scripts import PROMPTS, say
from paaludar.speech.prompt_cache import CachedSpeaker, fixed_sentences, join_wavs, sentences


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
    parts = sentences(say("kn", "checkin_ask", name="Kavya", product="ಬಟ್ಟೆ ಚೀಲ"))
    n_fixed = len([p for p in parts if p in speaker.fixed["kn"]])
    assert n_fixed >= 2 and "Kavya" in parts[0]
    speaker.speak(" ".join(parts), "kn")
    assert speaker.misses == n_fixed and any("Kavya" in c for c in speaker.tts.calls)
    before = len(speaker.tts.calls)
    speaker.speak(say("kn", "checkin_ask", name="Geetha", product="ಬಟ್ಟೆ ಚೀಲ"), "kn")
    new = speaker.tts.calls[before:]
    assert speaker.hits == n_fixed and all("Geetha" in c or "ಚೀಲ" in c for c in new)
    assert len(list(tmp_path.rglob("*.wav"))) == n_fixed  # nothing with a name in it


def test_numbers_are_spoken_fresh_as_words(speaker):
    speaker.speak(say("kn", "readback", n=18), "kn")
    speaker.speak(say("kn", "readback", n=19), "kn")
    assert "ಸರಿ, ಹದಿನೆಂಟು." in speaker.tts.calls and "ಸರಿ, ಹತ್ತೊಂಬತ್ತು." in speaker.tts.calls
    assert speaker.hits == 1  # "ಹೌದಾ?" is shared


def test_text_not_from_a_template_is_never_cached(speaker, tmp_path):
    speaker.speak("ಇದು ಹೊಸ ಸಂದೇಶ. ಇನ್ನೊಂದು ವಾಕ್ಯ.", "kn")
    assert speaker.hits == speaker.misses == 0 and not list(tmp_path.rglob("*.wav"))


def test_join_adds_short_gaps():
    with wave.open(io.BytesIO(join_wavs([_wav(0.5), _wav(0.5)]))) as w:
        assert abs(w.getnframes() / w.getframerate() - 1.15) < 0.01


def test_parts_come_one_at_a_time_and_prepared_audio_is_used(speaker, tmp_path):
    text = say("hi", "statement_body", made=212, paid=194, amount="4598 रुपये") + " " + say("hi", "vote_ask")
    folder = tmp_path / "call-1"
    speaker.prepare(text, "hi", folder)
    assert len(list(folder.glob("*.wav"))) == 1  # her statement; the vote question went to the shared cache
    before = len(speaker.tts.calls)
    parts = speaker.parts(text, "hi", folder)
    assert len(speaker.tts.calls) == before  # nothing made until asked for
    assert len(list(parts)) > 1 and len(speaker.tts.calls) == before  # all from disk
    list(speaker.parts(text, "hi"))  # without the folder her statement is made fresh
    assert len(speaker.tts.calls) == before + 1 and "212" not in "".join(speaker.tts.calls)
