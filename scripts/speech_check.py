"""Loopback check: prompt text -> TTS -> STT -> number parser, on Sarvam. Spends credits.

  uv run python scripts/speech_check.py kn
  uv run python scripts/speech_check.py hi

Prints what was sent (TTS characters, STT audio seconds) so dashboard credit use can be divided
per call turn. Synthetic speech is far cleaner than a phone call; a pass here is necessary, not sufficient.
"""

import io
import sys
import time
import wave

from paaludar import speech
from paaludar.ivr import dialog, numbers

COUNTS = (0, 7, 12, 18, 25, 40, 96, 150, 212, 2496)
CASES = {
    "kn": [("ಇವತ್ತು {} ಮಾಡಿದೆ.", n) for n in COUNTS] + [("ಹೌದು, ಸರಿ ಇದೆ.", "1"), ("ಇಲ್ಲ, ಮತ್ತೆ ಹೇಳುತ್ತೇನೆ.", "2")],
    "hi": [("आज {} बनाए.", n) for n in COUNTS] + [("हाँ, सही है.", "1"), ("नहीं, फिर से बताती हूँ.", "2")],
}


def seconds(wav: bytes) -> float:
    with wave.open(io.BytesIO(wav)) as w:
        return w.getnframes() / w.getframerate()


def main(lang: str) -> None:
    ok, chars, audio_s = 0, 0, 0.0
    for template, want in CASES[lang]:
        text = template.format(want) if isinstance(want, int) else template
        spoken = numbers.verbalize(text, lang)
        t0 = time.time()
        audio = speech.speak(text, lang)
        t1 = time.time()
        heard = speech.hear(audio, lang)
        t2 = time.time()
        chars += len(spoken)
        audio_s += seconds(audio)
        got = numbers.parse(heard) if isinstance(want, int) else dialog._key(None, heard)
        good = got == want
        ok += good
        print(f"{'ok ' if good else 'BAD'} want={want!s:>5} got={got!s:>5}  tts={t1 - t0:.1f}s stt={t2 - t1:.1f}s  "
              f"said={spoken!r} heard={heard!r}")
    print(f"{ok}/{len(CASES[lang])} correct | sent {len(CASES[lang])} TTS requests, {chars} chars; "
          f"{len(CASES[lang])} STT requests, {audio_s:.1f}s audio")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "kn")
