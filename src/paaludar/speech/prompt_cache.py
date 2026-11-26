"""Sentence-level TTS cache.

A prompt is synthesised one sentence at a time. A sentence is cached only if it appears word for
word in a prompt template with no placeholder (menus, instructions, goodbyes): the same on every
call. Sentences carrying a name, a count or money are synthesised fresh and never stored, and so
is any text that did not come from a template.
"""

import hashlib
import io
import re
import wave
from collections.abc import Iterator
from pathlib import Path

from ..ivr.numbers import verbalize
from .base import SpeechError, TextToSpeech

GAP_SECONDS = 0.15  # pause between sentences
_SENTENCE_END = re.compile(r"(?<=[.?!।])\s+")


def sentences(text: str) -> list[str]:
    return [p for p in _SENTENCE_END.split(text.strip()) if p]


def fixed_sentences(templates: dict[str, dict[str, str]]) -> dict[str, set[str]]:
    """Per language, every template sentence that has no {placeholder}."""
    return {lang: {s for t in table.values() for s in sentences(t) if "{" not in s}
            for lang, table in templates.items()}


class CachedSpeaker:
    def __init__(self, tts: TextToSpeech, folder: str | Path, fixed: dict[str, set[str]]):
        self.tts, self.folder, self.fixed = tts, Path(folder), fixed
        self.hits = self.misses = self.fresh = 0

    def _path(self, spoken: str, lang: str) -> Path:
        key = hashlib.sha256(f"{self.tts.voice_id(lang)}\n{lang}\n{spoken}".encode()).hexdigest()
        return self.folder / key[:2] / f"{key}.wav"

    def _cached(self, sentence: str, lang: str) -> bytes:
        spoken = verbalize(sentence, lang)
        path = self._path(spoken, lang)
        if path.exists():
            self.hits += 1
            return path.read_bytes()
        self.misses += 1
        audio = self.tts.synthesize(spoken, lang)
        _write(path, audio)
        return audio

    def _groups(self, text: str, lang: str) -> list[tuple[bool, str]]:
        """(fixed, text): each fixed sentence alone, consecutive per-call sentences joined into one
        request."""
        fixed = self.fixed.get(lang, set())
        groups: list[tuple[bool, str]] = []
        for sentence in sentences(text):
            if sentence in fixed:
                groups.append((True, sentence))
            elif groups and not groups[-1][0]:
                groups[-1] = (False, f"{groups[-1][1]} {sentence}")
            else:
                groups.append((False, sentence))
        if not groups:
            raise SpeechError("nothing to say")
        return groups

    def parts(self, text: str, lang: str, prepared: Path | None = None) -> Iterator[bytes]:
        """One wav per group, made only when asked for, so the first can play while the rest is
        made. Per-call sentences rendered before the call (see prepare) are read from `prepared`."""
        for is_fixed, chunk in self._groups(text, lang):
            if is_fixed:
                yield self._cached(chunk, lang)
                continue
            spoken = verbalize(chunk, lang)
            path = prepared / self._path(spoken, lang).name if prepared else None
            if path and path.exists():
                yield path.read_bytes()
            else:
                self.fresh += 1
                yield self.tts.synthesize(spoken, lang)

    def prepare(self, text: str, lang: str, folder: Path) -> None:
        """Render a call's per-call sentences into its own folder before the phone rings (and make
        sure its fixed ones are cached). The folder is deleted when the call ends."""
        for is_fixed, chunk in self._groups(text, lang):
            if is_fixed:
                self._cached(chunk, lang)
                continue
            spoken = verbalize(chunk, lang)
            path = folder / self._path(spoken, lang).name
            if not path.exists():
                self.fresh += 1
                _write(path, self.tts.synthesize(spoken, lang))

    def speak(self, text: str, lang: str) -> bytes:
        return join_wavs(list(self.parts(text, lang)))


def _write(path: Path, audio: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(audio)
    tmp.replace(path)  # atomic: a reader never sees half a file


def join_wavs(parts: list[bytes]) -> bytes:
    params, frames = None, []
    for part in parts:
        with wave.open(io.BytesIO(part)) as w:
            p = (w.getnchannels(), w.getsampwidth(), w.getframerate())
            if params is None:
                params = p
            elif p != params:
                raise SpeechError(f"cannot join audio with different formats {params} and {p}")
            if frames:
                frames.append(b"\x00" * int(GAP_SECONDS * p[2]) * p[0] * p[1])
            frames.append(w.readframes(w.getnframes()))
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(params[0])
        w.setsampwidth(params[1])
        w.setframerate(params[2])
        w.writeframes(b"".join(frames))
    return out.getvalue()
