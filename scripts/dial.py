"""Ring a real phone with a call flow, acting as a simulated member. The number must be in
EXOTEL_ALLOWED_NUMBERS. The telephony server and tunnel must be running.

  uv run python scripts/dial.py checkin SIM-SHG-01-M02 1 --to +919366407313
"""

import argparse
from datetime import date

from paaludar.db import SessionLocal
from paaludar.services import WorkflowError
from paaludar.telephony import exotel, service

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("flow", choices=["checkin", "accept", "offer"])
    ap.add_argument("member")
    ap.add_argument("order", type=int)
    ap.add_argument("--to", help="test phone to ring instead of the member's number")
    ap.add_argument("--day", type=date.fromisoformat, default=date.today())
    ap.add_argument("--ref", type=int)
    args = ap.parse_args()
    with SessionLocal() as s:
        try:
            call = service.place_call(s, args.flow, args.member, args.order, args.day, args.ref, args.to)
        except (WorkflowError, exotel.TelephonyError) as e:
            raise SystemExit(f"error: {e}")
        print(f"call {call.id}: ringing {call.dialled}, Exotel sid {call.provider_sid}")
