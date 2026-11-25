"""Sarvam AI speech: Bulbul (TTS) and Saaras (STT), over REST.

Docs: https://docs.sarvam.ai/api-reference/text-to-speech/convert
      https://docs.sarvam.ai/api-reference/speech-to-text/transcribe
"""

import base64

import httpx

from .base import SpeechError, UnsupportedLanguage

BASE = "https://api.sarvam.ai"
LANG = {"kn": "kn-IN", "hi": "hi-IN", "en": "en-IN"}
TTS_MAX_CHARS = 2500


def _code(lang: str) -> str:
    if lang not in LANG:
        raise UnsupportedLanguage(f"no Sarvam language code for {lang!r}")
    return LANG[lang]


def _error(kind: str, r: httpx.Response) -> SpeechError:
    try:
        body = r.json()
        detail = body.get("error", body)
        detail = f"{detail.get('code', '')} {detail.get('message', '')}".strip() if isinstance(detail, dict) else detail
    except ValueError:
        detail = r.text[:200]
    return SpeechError(f"sarvam {kind} {r.status_code}: {detail}")


class SarvamTTS:
    name = "sarvam-bulbul"

    def __init__(self, key: str, model: str, speakers: dict[str, str], sample_rate: int, timeout: float = 30):
        self.key, self.model, self.speakers, self.rate, self.timeout = key, model, speakers, sample_rate, timeout

    def voice_id(self, lang: str) -> str:
        return f"{self.name}/{self.model}/{self.speakers.get(lang, self.speakers['en'])}/{self.rate}"

    def synthesize(self, text: str, lang: str) -> bytes:
        if len(text) > TTS_MAX_CHARS:
            raise SpeechError(f"prompt is {len(text)} chars; Sarvam allows {TTS_MAX_CHARS}")
        r = httpx.post(f"{BASE}/text-to-speech", headers={"api-subscription-key": self.key}, timeout=self.timeout, json={
            "text": text, "model": self.model, "language_code": _code(lang),
            "speaker": self.speakers.get(lang, self.speakers["en"]), "speech_sample_rate": self.rate,
        })
        if r.status_code != 200:
            raise _error("tts", r)
        return base64.b64decode("".join(r.json()["audios"]))


class SarvamSTT:
    name = "sarvam-saaras"

    def __init__(self, key: str, model: str, timeout: float = 30):
        self.key, self.model, self.timeout = key, model, timeout

    def transcribe(self, audio: bytes, lang: str, filename: str = "audio.wav") -> str:
        r = httpx.post(f"{BASE}/speech-to-text", headers={"api-subscription-key": self.key}, timeout=self.timeout,
                       files={"file": (filename, audio)},
                       data={"model": self.model, "language_code": _code(lang), "mode": "transcribe"})
        if r.status_code != 200:
            raise _error("stt", r)
        return r.json()["transcript"]
