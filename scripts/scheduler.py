"""The evening round. Simulated by default: calls are created but no phone rings; answer them with
the simulator (POST /calls/{id}/input). Calls not answered in 10 minutes count as missed and are
retried 20 minutes later, at most 3 tries, never after 9 pm India time.

  uv run python scripts/scheduler.py plan --day 2026-12-01      # queue that evening's calls
  uv run python scripts/scheduler.py tick --now 2026-12-01T19:00:00+05:30   # one pass at that time
  uv run python scripts/scheduler.py status --day 2026-12-01
  uv run python scripts/scheduler.py run                        # loop: every 30 s, real clock

Ring a real phone (allowlisted, one member at a time) instead of simulating:

  uv run python scripts/scheduler.py run --dial --to +91XXXXXXXXXX --member SIM-SHG-01-M02
"""

import argparse
import time
from datetime import UTC, date, datetime

from paaludar import scheduler
from paaludar.core import schedule
from paaludar.db import SessionLocal
from paaludar.telephony import service

TICK_SECONDS = 30


def show(day: date) -> None:
    with SessionLocal() as s:
        for j in scheduler.jobs_for(s, day):
            when = datetime.fromisoformat(j["due_at"]).astimezone(schedule.IST).strftime("%H:%M")
            print(f"  {j['member']:<16} {j['flow']:<9} try {j['attempt']} at {when}  {j['status']}"
                  + (f"  call {j['call']}" if j["call"] else "") + (f"  ({j['note']})" if j["note"] else ""))
        for j in scheduler.gave_up(s, day):
            print(f"unreached: {j.member_id} {j.flow}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["plan", "tick", "status", "run"])
    ap.add_argument("--day", type=date.fromisoformat)
    ap.add_argument("--now", type=datetime.fromisoformat, help="treat this as the time (tick only)")
    ap.add_argument("--dial", action="store_true", help="ring a real phone instead of simulating")
    ap.add_argument("--to", help="the allowlisted phone to ring (required with --dial)")
    ap.add_argument("--member", action="append", help="only this member's calls (required with --dial)")
    args = ap.parse_args()
    if args.dial and not (args.to and args.member):
        raise SystemExit("error: --dial needs --to and --member, so only one test phone is ever rung")
    place = (lambda s, job: service.place_call(s, job.flow, job.member_id, job.order_id, job.day, job.ref_id, args.to)) \
        if args.dial else scheduler.simulated
    members = set(args.member) if args.member else None

    if args.cmd == "plan":
        day = args.day or schedule.today(datetime.now(UTC))
        with SessionLocal() as s:
            n = scheduler.plan_round(s, day)
            s.commit()
        print(f"{day}: {n} calls queued")
        show(day)
    elif args.cmd == "status":
        show(args.day or schedule.today(datetime.now(UTC)))
    elif args.cmd == "tick":
        now = args.now or datetime.now(UTC)
        with SessionLocal() as s:
            print(scheduler.tick(s, now, place, members))
        show(schedule.today(now))
    else:
        print(f"scheduler running ({'dialling ' + args.to if args.dial else 'simulated'}); Ctrl+C stops it")
        while True:
            with SessionLocal() as s:
                out = scheduler.tick(s, datetime.now(UTC), place, members)
            if out["planned"] or out["settled"] or out["handled"]:
                print(datetime.now(schedule.IST).strftime("%H:%M:%S"), out, flush=True)
            time.sleep(TICK_SECONDS)
