"""speak(): prompt text -> audio, with every number turned into words first.
hear(): audio -> transcript. The call engine parses numbers from the transcript.

Provider: Sarvam (see docs/speech-sarvam.md). Needs SARVAM_API_KEY in .env.
"""

from collections.abc import Iterator
from functools import cache
from pathlib import Path

from ..db import settings
from .base import SpeechError, SpeechToText, TextToSpeech, UnsupportedLanguage
from ..ivr.scripts import PROMPTS
from .prompt_cache import CachedSpeaker, fixed_sentences
from .sarvam import SarvamSTT, SarvamTTS

__all__ = ["SpeechError", "UnsupportedLanguage", "hear", "prepare", "speak", "speak_parts", "speaker", "stt", "tts"]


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


@cache
def speaker() -> CachedSpeaker:
    return CachedSpeaker(tts(), settings.tts_cache_dir, fixed_sentences(PROMPTS))


def speak(text: str, lang: str) -> bytes:
    """Numbers become words; fixed template sentences come from the cache."""
    return speaker().speak(text, lang)


def speak_parts(text: str, lang: str, prepared: Path | None = None) -> Iterator[bytes]:
    """The same audio as speak(), one piece at a time, so playing can start before it is all made."""
    return speaker().parts(text, lang, prepared)


def prepare(text: str, lang: str, folder: Path) -> None:
    """Render what a call will say before it is placed (see telephony.service.place_call)."""
    speaker().prepare(text, lang, folder)


def hear(audio: bytes, lang: str, filename: str = "audio.wav") -> str:
    return stt().transcribe(audio, lang, filename)
