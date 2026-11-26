"""Play a call in the terminal, as a feature phone would hear it. Uses the real database.

  uv run python -m paaludar.ivr.simulate checkin SIM-SHG-01-M02 1 --day 2026-11-26
  uv run python -m paaludar.ivr.simulate accept  SIM-SHG-01-M02 1 --ref <assignment id>

Type keypad input like 18# or *, or prefix speech with ':' (e.g. ':ಹದಿನೆಂಟು').

With --voice, every prompt is synthesised to data/calls/<call>/NN.wav, and two more inputs work:
  @path/to/reply.wav   transcribe a recording
  ~ಹದಿನೆಂಟು ಮಾಡಿದೆ      synthesise this reply, then transcribe it (loopback, no microphone needed)
"""

import argparse
from datetime import date
from pathlib import Path

from .. import calls, speech
from ..db import SessionLocal
from ..services import WorkflowError


def _voice_out(folder: Path, n: int, text: str, lang: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{n:02d}.wav"
    path.write_bytes(speech.speak(text, lang))
    print(f"  [audio: {path}]")


def _voice_in(raw: str, lang: str) -> str:
    audio = Path(raw[1:]).read_bytes() if raw.startswith("@") else speech.speak(raw[1:], lang)
    heard = speech.hear(audio, lang)
    print(f"  [heard: {heard}]")
    return heard


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("flow", choices=["checkin", "accept", "offer", "statement"])
    ap.add_argument("member")
    ap.add_argument("order", type=int)
    ap.add_argument("--day", type=date.fromisoformat, default=date.today())
    ap.add_argument("--ref", type=int, help="assignment id (accept), transfer id (offer) or payout line id (statement)")
    ap.add_argument("--voice", action="store_true", help="synthesise prompts; accept @file.wav and ~text replies")
    args = ap.parse_args()

    with SessionLocal() as s:
        try:
            call, turn = calls.start_call(s, args.flow, args.member, args.order, args.day, args.ref)
            s.commit()
            lang, folder, n = call.state["lang"], Path("data/calls") / str(call.id), 0
            print(f"[phone rings: {args.member}]\n> {turn.say}")
            if args.voice:
                _voice_out(folder, n, turn.say, lang)
            while not turn.done:
                try:
                    raw = input("keypad> ").strip()
                except EOFError:
                    print("\n[hung up]")
                    break
                if raw[:1] == ":":
                    heard = raw[1:]
                elif args.voice and raw[:1] in ("@", "~"):
                    heard = _voice_in(raw, lang)
                else:
                    heard = None
                turn = calls.call_input(s, call, None if heard is not None else raw, heard)
                s.commit()
                if turn.listen:
                    print("  [filler ignored, still listening]")
                    continue
                n += 1
                print(f"> {turn.say}")
                if args.voice:
                    _voice_out(folder, n, turn.say, lang)
        except (WorkflowError, speech.SpeechError) as e:
            s.rollback()
            print(f"error: {e}")
    print("[call ended]")


if __name__ == "__main__":
    main()
