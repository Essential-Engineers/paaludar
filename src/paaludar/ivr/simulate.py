"""Play a call in the terminal, as a feature phone would hear it. Uses the real database.

  uv run python -m paaludar.ivr.simulate checkin SIM-SHG-01-M02 1 --day 2026-11-26
  uv run python -m paaludar.ivr.simulate accept  SIM-SHG-01-M02 1 --ref <assignment id>

Type keypad input like 18# or *, or prefix speech with ':' (e.g. ':೧೮').
"""

import argparse
from datetime import date

from .. import calls
from ..db import SessionLocal
from ..services import WorkflowError


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("flow", choices=["checkin", "accept", "offer"])
    ap.add_argument("member")
    ap.add_argument("order", type=int)
    ap.add_argument("--day", type=date.fromisoformat, default=date.today())
    ap.add_argument("--ref", type=int, help="assignment id (accept) or transfer id (offer)")
    args = ap.parse_args()

    with SessionLocal() as s:
        try:
            call, turn = calls.start_call(s, args.flow, args.member, args.order, args.day, args.ref)
            s.commit()
            print(f"[phone rings: {args.member}]\n> {turn.say}")
            while not turn.done:
                raw = input("keypad> ").strip()
                speech = raw[1:] if raw.startswith(":") else None
                turn = calls.call_input(s, call, None if speech is not None else raw, speech)
                s.commit()
                print(f"> {turn.say}")
        except WorkflowError as e:
            s.rollback()
            print(f"error: {e}")
    print("[call ended]")


if __name__ == "__main__":
    main()
