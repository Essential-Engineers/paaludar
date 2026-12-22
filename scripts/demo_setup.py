"""Reset the dev database to a demo state: simulated data, one cloth-bag order in production,
every member's share accepted. Prints the order id for calls and the simulator.

  uv run python scripts/demo_setup.py
  uv run python scripts/demo_setup.py --stage voting   # also: Hindi group delivered, payout vote open
  uv run python scripts/demo_setup.py --stage voting --groups SIM-SHG-03 SIM-SHG-01   # and a Kannada one
  uv run python scripts/demo_setup.py --stage deciding   # voting, and one approval short of a majority
  uv run python scripts/demo_setup.py --stage showcase   # deciding, and the other groups' first counts are in

It wipes the database, so it refuses to run anywhere but a developer's machine or the demo
(src/paaludar/reset_guard.py). The demo runs it with --stage showcase every night (deploy/environment.sh).

With --stage deciding, simulated members (not M02) have heard their statements and approved, one
short of a majority, so M02's yes on a live statement call approves the payout. Then the federation
releases it once the buyer's payment is recorded: scripts/release.py <order> <group> --buyer-pays <ref>.
M05's simulated UPI ID fails; her leader proposes a new one (--fix <group>-M05 --upi <id>) and she
confirms it (dial.py account, or --confirm). Works once: rerun this to repeat.

With --stage voting, each group (default SIM-SHG-03) hands everything in (the leader sends back 4 of M03's), the buyer
rejects 10 untagged, the group is closed, its payout prepared (10% fund) and the vote opened, so
statement calls work: scripts/dial.py statement SIM-SHG-03-M02 <order> --to <phone>, PIN 1234.
"""

import argparse
from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient

from sqlalchemy import select

from paaludar import payouts
from paaludar.api.access import guard, trusted_guard
from paaludar.api.main import app
from paaludar.core.payout import Vote
from paaludar.db import SessionLocal
from paaludar.models import Payout
from paaludar.core.money import rupees
from paaludar.core.schedule import IST
from paaludar.seed import seed

GROUPS = ("SIM-SHG-01", "SIM-SHG-02", "SIM-SHG-03", "SIM-SHG-04")  # SHG-03 speaks Hindi, the rest Kannada


def to_voting(c: TestClient, oid: int, g: str) -> None:
    leader, fed = f"{g}-M01", "SIM-CLF-01:office-bearer"
    order = c.get(f"/orders/{oid}").json()
    passed = 0
    for a in order["assignments"]:
        if a["member"].startswith(g) and a["accepted"]:
            ok = a["accepted"] - (4 if a["member"] == f"{g}-M03" else 0)
            passed += ok
            c.post(f"/orders/{oid}/handovers", json={"member_id": a["member"], "handed_in": a["accepted"],
                                                     "passed": ok, "leader": leader})
    sent = min(passed, next(x["proposed"] for x in order["shares"] if x["group"] == g))
    c.post(f"/orders/{oid}/groups/{g}/receipt", json={"day": date.today().isoformat(), "sent": sent,
                                                      "accepted": sent - 10, "buyer_ref": "GRN-DEMO-1", "actor": fed})
    c.post(f"/orders/{oid}/groups/{g}/close", json={"actor": fed})
    c.post(f"/orders/{oid}/groups/{g}/payout", json={"leader": leader, "fund_bp": 1000})
    p = c.post(f"/orders/{oid}/groups/{g}/payout/vote", json={"leader": leader}).json()
    print(f"{g}: payout {p['status']}, labour pool Rs {p['inr']['labour_pool']}")
    for x in p["statements"][:3]:
        print(f"  {x['member']} {x['name']}: made {x['made']}, paid {x['paid_pieces']}, Rs {x['share_inr']}")


def almost_approved(oid: int, g: str) -> None:
    """Simulated approvals, one short of a majority. Each goes through the same rules as a call:
    she hears her statement first. M02 is left for the live call."""
    with SessionLocal.begin() as s:
        p = s.scalars(select(Payout).where(Payout.order_id == oid, Payout.group_id == g)).one()
        others = [ln for ln in p.lines if ln.member_id != f"{g}-M02"]
        for ln in others[:len(p.lines) // 2]:
            payouts.mark_heard(s, ln, via="sim")
            payouts.record_vote(s, ln, Vote.APPROVE, via="sim")
        r = payouts.tally(p)
    print(f"  {r.approvals} of {r.eligible} approved (simulated); {g}-M02's yes decides it")


def first_counts(c: TestClient, oid: int, day: date, but: tuple[str, ...]) -> None:
    """A first evening's counts from the groups still making, so every home page has today's news."""
    for a in c.get(f"/orders/{oid}").json()["assignments"]:
        g, _, m = a["member"].rpartition("-M")
        if g not in but and a["accepted"] and 2 <= int(m) <= 7:
            made = min(a["accepted"], 10 + int(m))
            c.post(f"/orders/{oid}/checkins", json={"member_id": a["member"], "day": day.isoformat(), "made": made})


def build(stage: str = "production", groups=("SIM-SHG-03",), today: date | None = None) -> int:
    """Reseed and walk the order to `stage`; returns the order id. Runs the API in-process as a
    trusted principal (each request names its actor) and restores the real guard afterwards."""
    seed()
    before = app.dependency_overrides.get(guard)
    app.dependency_overrides[guard] = trusted_guard  # in this process only: the script names each actor
    try:
        c = TestClient(app)
        day = today or datetime.now(IST).date()
        oid = c.post("/orders", json={
            "federation_id": "SIM-CLF-01", "buyer": "Simulated Corporate Buyer", "product": "cloth bag",
            "quantity": 10_000, "price_per_piece": rupees(48), "material_per_piece": rupees(18),
            "overhead_total": rupees(20_000), "due": (day + timedelta(days=21)).isoformat(),
        }).json()["id"]
        c.post(f"/orders/{oid}/quote", json={"daily_wage": rupees(400)})
        c.post(f"/orders/{oid}/split", json={"today": day.isoformat()})
        c.post(f"/orders/{oid}/split/approve", json={"approver": "SIM-CLF-01:office-bearer"})
        for g in GROUPS:
            c.post(f"/orders/{oid}/groups/{g}/split", json={"leader": f"{g}-M01", "today": day.isoformat()})
        for a in c.get(f"/orders/{oid}").json()["assignments"]:
            c.post(f"/assignments/{a['id']}/respond", json={"accept": a["proposed"]})
        print(f"order {oid} in production; members accepted their shares")
        if stage in ("voting", "deciding", "showcase"):
            for g in groups:
                to_voting(c, oid, g)
                if stage != "voting":
                    almost_approved(oid, g)
        if stage == "showcase":
            first_counts(c, oid, day, tuple(groups))
    finally:
        if before is None:
            app.dependency_overrides.pop(guard, None)
        else:
            app.dependency_overrides[guard] = before
    return oid


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["production", "voting", "deciding", "showcase"], default="production")
    ap.add_argument("--groups", nargs="+", choices=GROUPS, default=["SIM-SHG-03"], help="groups taken to voting")
    args = ap.parse_args()
    build(args.stage, args.groups)
