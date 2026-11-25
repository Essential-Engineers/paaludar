"""Speech provider interface. Pick one with SPEECH_BACKEND in .env."""

from typing import Protocol


class SpeechError(RuntimeError):
    pass


class UnsupportedLanguage(SpeechError):
    pass


class TextToSpeech(Protocol):
    name: str

    def synthesize(self, text: str, lang: str) -> bytes:
        """Text with numbers already as words -> WAV bytes."""
        ...


class SpeechToText(Protocol):
    name: str

    def transcribe(self, audio: bytes, lang: str, filename: str = "audio.wav") -> str:
        """Audio (any common format) -> transcript in the language's script."""
        ...
