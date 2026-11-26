"""Exotel AgentStream (Voicebot applet) <-> our call engine, one websocket per call.

Protocol: https://developer.exotel.com/docs/agentstream/websocket-protocol
In:  connected, start, media (base64 PCM), dtmf, mark (our audio finished playing), stop
Out: media, mark, clear (drop queued audio when she presses a key mid-prompt)

Turn loop: play the prompt (what only this call says is rendered before the phone rings), then listen. A keypress answers at once (a count ends with # or a
3 s pause); speech is cut by the endpointer and sent to Sarvam. Silence for 8 s counts as no
answer, and the dialog asks again. A filler sound ("hmm") is ignored and we keep listening. After the last prompt finishes, the stream is closed so the
flow moves to its next applet (a Hangup).
"""

import asyncio
import base64
import logging
import time

from fastapi import WebSocket, WebSocketDisconnect

from .. import calls, speech
from ..core.pin import PIN_LENGTH
from ..db import SessionLocal
from ..ivr import dialog
from ..models import Call
from ..speech.prompt_cache import GAP_SECONDS
from ..services import WorkflowError
from . import audio, service

log = logging.getLogger("paaludar.bridge")

DIGIT_PAUSE_S = 3.0
NO_INPUT_S = 6.0
FIND_CALL_TRIES = 10  # the stream can connect before our dial() has stored Exotel's Call Sid


class Bridge:
    def __init__(self, ws: WebSocket, verified: bool = True, token: str = ""):
        self.ws = ws
        self.verified, self.token = verified, token
        self.stream_sid: str | None = None
        self.call_id: int | None = None
        self.lang = "kn"
        self.mode = "idle"  # idle | playing | listening | busy
        self.ending = False
        self.marks = 0
        self.pending_mark: str | None = None
        self.digits = ""
        self.digit_deadline: float | None = None
        self.listen_deadline: float | None = None
        self.endpointer = audio.Endpointer()
        self.wants_number = False
        self.secret = False  # waiting for a PIN: keypad only, nothing logged, no audio to the recogniser

    # ---- sending ----

    async def send(self, msg: dict) -> None:
        await self.ws.send_json({"stream_sid": self.stream_sid, **msg})

    async def say(self, text: str) -> None:
        """Each piece is sent as soon as it is made, so she hears the first while the rest is made."""
        self.mode = "playing"
        parts = speech.speak_parts(text, self.lang, service.call_dir(self.call_id))
        gap = b""
        while (wav := await asyncio.to_thread(next, parts, None)) is not None:
            for chunk in audio.chunks(gap + audio.wav_to_pcm(wav)):
                await self.send({"event": "media", "media": {"payload": base64.b64encode(chunk).decode()}})
            gap = b"\x00\x00" * int(GAP_SECONDS * audio.RATE)
        self.marks += 1
        self.pending_mark = f"p{self.marks}"
        await self.send({"event": "mark", "mark": {"name": self.pending_mark}})

    # ---- answers ----

    def _input(self, digits: str | None, heard: str | None) -> tuple[dialog.Turn, bool, bool]:
        with SessionLocal() as s:
            call = s.get(Call, self.call_id)
            try:
                turn = calls.call_input(s, call, digits, heard)
                s.commit()
            except WorkflowError as e:
                s.rollback()
                log.warning("call %s: %s", self.call_id, e)
                from ..ivr.scripts import say as prompt
                return dialog.Turn(prompt(self.lang, "goodbye_retry"), done=True), False, False
            log.info("call %s -> %s", self.call_id, call.state["state"])
            return turn, dialog.wants_number(call.state), dialog.is_secret(call.state)

    async def answer(self, digits: str | None = None, heard: str | None = None) -> None:
        self.mode = "busy"
        self.digits, self.digit_deadline, self.listen_deadline = "", None, None
        turn, self.wants_number, self.secret = await asyncio.to_thread(self._input, digits, heard)
        if turn.listen:
            self._listen()
            return
        self.ending = turn.done
        await self.say(turn.say)

    def _listen(self) -> None:
        self.mode = "listening"
        self.endpointer = audio.Endpointer()
        self.listen_deadline = time.monotonic() + NO_INPUT_S

    # ---- incoming events ----

    async def on_start(self, msg: dict) -> None:
        start = msg.get("start", {})
        if not self.verified:
            params = start.get("custom_parameters") or {}
            if not isinstance(params, dict) or params.get("token") != self.token:
                keys = sorted(params) if isinstance(params, dict) else type(params).__name__
                raise PermissionError(f"stream token missing or wrong (custom_parameters keys: {keys})")
            self.verified = True
        self.stream_sid = start.get("stream_sid") or msg.get("stream_sid")
        numbers = [start.get("from", ""), start.get("to", "")]
        for _ in range(FIND_CALL_TRIES):
            with SessionLocal() as s:
                call = service.find_call(s, start.get("call_sid"), numbers)
                if call:
                    self.call_id, self.lang = call.id, call.state["lang"]
                    self.wants_number = dialog.wants_number(call.state)
                    self.secret = dialog.is_secret(call.state)
                    first = call.state["say"]
                    break
            await asyncio.sleep(0.3)
        else:
            raise LookupError(f"no call for {start.get('call_sid')} {numbers}")
        log.info("call %s connected (stream %s)", self.call_id, self.stream_sid)
        await self.say(first)  # rendered before the phone rang (service.place_call)

    async def on_dtmf(self, digit: str) -> None:
        log.info("call %s key %r (%s)", self.call_id, "*" * len(digit) if self.secret else digit, self.mode)
        if self.mode == "busy" or self.ending:
            return
        if self.mode == "playing":  # barge-in: she already knows what to press
            await self.send({"event": "clear"})
            self.pending_mark = None
            self._listen()
        if not self.wants_number:
            await self.answer(digits=digit)
        elif digit == "#":
            await self.answer(digits=self.digits + "#")
        elif digit == "*" and not self.digits:
            await self.answer(digits="*")
        else:
            self.digits += digit
            self.digit_deadline = time.monotonic() + DIGIT_PAUSE_S
            if self.secret and len(self.digits) == PIN_LENGTH:
                await self.answer(digits=self.digits)

    async def on_media(self, payload: str) -> None:
        if self.mode != "listening" or self.digits or self.secret:
            return
        pcm = base64.b64decode(payload)
        for i in range(0, len(pcm) - audio.FRAME_BYTES + 1, audio.FRAME_BYTES):
            utterance = self.endpointer.feed(pcm[i:i + audio.FRAME_BYTES])
            if self.endpointer.speaking:
                self.listen_deadline = time.monotonic() + NO_INPUT_S
            if utterance:
                self.mode = "busy"
                try:
                    heard = await asyncio.to_thread(speech.hear, audio.pcm_to_wav(utterance), self.lang)
                except speech.SpeechError as e:
                    log.warning("call %s: stt failed: %s", self.call_id, e)
                    heard = ""
                log.info("call %s heard %r", self.call_id, heard)
                await self.answer(heard=heard)
                return

    async def on_mark(self, name: str) -> bool:
        """Returns False when the call should end."""
        if name != self.pending_mark:
            return True
        self.pending_mark = None
        if self.ending:
            return False
        self._listen()
        return True

    async def tick(self) -> None:
        now = time.monotonic()
        if self.digit_deadline and now >= self.digit_deadline:
            await self.answer(digits=self.digits)
        elif self.mode == "listening" and self.listen_deadline and now >= self.listen_deadline:
            await self.answer()  # no answer: the dialog repeats the question or says goodbye

    # ---- loop ----

    async def run(self) -> None:
        try:
            await self._run()
        finally:
            if self.call_id is not None:
                service.forget_audio(self.call_id)

    async def _run(self) -> None:
        try:
            while True:
                try:
                    msg = await asyncio.wait_for(self.ws.receive_json(), timeout=0.2)
                except TimeoutError:
                    await self.tick()
                    continue
                event = msg.get("event")
                if not self.verified and event not in ("connected", "start"):
                    continue  # ignore audio until the start message proves the token
                if event == "start":
                    await self.on_start(msg)
                elif event == "media":
                    await self.on_media(msg.get("media", {}).get("payload", ""))
                elif event == "dtmf":
                    await self.on_dtmf(str(msg.get("dtmf", {}).get("digit", "")))
                elif event == "mark":
                    if not await self.on_mark(msg.get("mark", {}).get("name", "")):
                        break
                elif event == "stop":
                    log.info("call %s stopped: %s", self.call_id, msg.get("stop", {}).get("reason"))
                    return
                await self.tick()
        except WebSocketDisconnect:
            return
        except (PermissionError, LookupError) as e:
            log.warning("stream closed: %s", e)
            await self.ws.close(code=1008)
            return
        await self.ws.close()
