"""Audio helpers for the phone stream: raw 16-bit mono PCM at 8 kHz, base64 over the websocket."""

import array
import io
import math
import wave

RATE = 8000
FRAME_BYTES = 320  # 20 ms at 8 kHz, 16-bit mono; Exotel wants chunks in multiples of this
CHUNK_BYTES = 3200  # 200 ms per message (Exotel: 3,200 to 100,000 bytes)


def wav_to_pcm(wav: bytes) -> bytes:
    with wave.open(io.BytesIO(wav)) as w:
        if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (1, 2, RATE):
            raise ValueError(f"need 8 kHz 16-bit mono, got {w.getframerate()} Hz, {w.getnchannels()} ch")
        return w.readframes(w.getnframes())


def pcm_to_wav(pcm: bytes) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)
    return out.getvalue()


def chunks(pcm: bytes) -> list[bytes]:
    """Split for sending; the last chunk is padded with silence to a valid size."""
    out = [pcm[i:i + CHUNK_BYTES] for i in range(0, len(pcm), CHUNK_BYTES)]
    if out:
        last = out[-1]
        size = max(CHUNK_BYTES, -(-len(last) // FRAME_BYTES) * FRAME_BYTES)
        out[-1] = last + b"\x00" * (size - len(last))
    return out


def rms(frame: bytes) -> float:
    samples = array.array("h", frame[: len(frame) // 2 * 2])
    return math.sqrt(sum(x * x for x in samples) / len(samples)) if samples else 0.0


class Endpointer:
    """Decides when the member has finished speaking, from 20 ms frames.

    Speech starts after START_FRAMES loud frames; it ends after END_FRAMES quiet ones.
    The threshold adapts to the line's background noise measured before she speaks.
    """

    START_FRAMES = 3  # 60 ms
    END_FRAMES = 35  # 700 ms of quiet
    MAX_FRAMES = 400  # 8 s per answer
    MIN_THRESHOLD = 300.0

    def __init__(self):
        self.noise: list[float] = []
        self.loud = self.quiet = 0
        self.speaking = False
        self.audio = bytearray()

    @property
    def threshold(self) -> float:
        floor = sorted(self.noise)[len(self.noise) // 2] if self.noise else 0.0
        return max(self.MIN_THRESHOLD, 3 * floor)

    def feed(self, frame: bytes) -> bytes | None:
        """Returns her utterance (PCM) once it ends, else None."""
        level = rms(frame)
        if not self.speaking:
            if level > self.threshold:
                self.loud += 1
                self.audio += frame
                if self.loud >= self.START_FRAMES:
                    self.speaking = True
            else:
                self.loud = 0
                self.audio.clear()
                if len(self.noise) < 50:
                    self.noise.append(level)
            return None
        self.audio += frame
        self.quiet = self.quiet + 1 if level <= self.threshold else 0
        if self.quiet >= self.END_FRAMES or len(self.audio) >= self.MAX_FRAMES * FRAME_BYTES:
            done = bytes(self.audio)
            self.__init__()
            return done
        return None
