"""speak(): prompt text -> audio, with every number turned into words first.
hear(): audio -> transcript. The call engine parses numbers from the transcript.

Provider: Sarvam (see docs/speech-sarvam.md). Needs SARVAM_API_KEY in .env.
"""

from functools import cache

from ..db import settings
from ..ivr.numbers import verbalize
from .base import SpeechError, SpeechToText, TextToSpeech, UnsupportedLanguage
from .sarvam import SarvamSTT, SarvamTTS

__all__ = ["SpeechError", "UnsupportedLanguage", "hear", "speak", "stt", "tts"]


def _key() -> str:
    if not settings.sarvam_api_key:
        raise SpeechError("SARVAM_API_KEY is not set in .env")
    return settings.sarvam_api_key


@cache
def tts() -> TextToSpeech:
    speakers = {"kn": settings.sarvam_speaker_kn, "hi": settings.sarvam_speaker_hi, "en": settings.sarvam_speaker_en}
    return SarvamTTS(_key(), settings.sarvam_tts_model, speakers, settings.sarvam_sample_rate)


@cache
def stt() -> SpeechToText:
    return SarvamSTT(_key(), settings.sarvam_stt_model)


def speak(text: str, lang: str) -> bytes:
    return tts().synthesize(verbalize(text, lang), lang)


def hear(audio: bytes, lang: str, filename: str = "audio.wav") -> str:
    return stt().transcribe(audio, lang, filename)
