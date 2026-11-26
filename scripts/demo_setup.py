"""Reset the dev database to a demo state: simulated data, one cloth-bag order in production,
every member's share accepted. Prints the order id for calls and the simulator.

  uv run python scripts/demo_setup.py
  uv run python scripts/demo_setup.py --stage voting   # also: Hindi group delivered, payout vote open
  uv run python scripts/demo_setup.py --stage voting --groups SIM-SHG-03 SIM-SHG-01   # and a Kannada one

With --stage voting, each group (default SIM-SHG-03) hands everything in (the leader sends back 4 of M03's), the buyer
rejects 10 untagged, the group is closed, its payout prepared (10% fund) and the vote opened, so
statement calls work: scripts/dial.py statement SIM-SHG-03-M02 <order> --to <phone>, PIN 1234.
"""

import argparse
from datetime import date

from fastapi.testclient import TestClient

from paaludar.api.main import app
from paaludar.core.money import rupees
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


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["production", "voting"], default="production")
    ap.add_argument("--groups", nargs="+", choices=GROUPS, default=["SIM-SHG-03"], help="groups taken to voting")
    args = ap.parse_args()
    seed()
    c = TestClient(app)
    today = date.today().isoformat()
    oid = c.post("/orders", json={
        "federation_id": "SIM-CLF-01", "buyer": "Simulated Corporate Buyer", "product": "cloth bag",
        "quantity": 10_000, "price_per_piece": rupees(48), "material_per_piece": rupees(18),
        "overhead_total": rupees(20_000), "due": "2026-12-15",
    }).json()["id"]
    c.post(f"/orders/{oid}/quote", json={"daily_wage": rupees(400)})
    c.post(f"/orders/{oid}/split", json={"today": today})
    c.post(f"/orders/{oid}/split/approve", json={"approver": "SIM-CLF-01:office-bearer"})
    for g in GROUPS:
        c.post(f"/orders/{oid}/groups/{g}/split", json={"leader": f"{g}-M01", "today": today})
    for a in c.get(f"/orders/{oid}").json()["assignments"]:
        c.post(f"/assignments/{a['id']}/respond", json={"accept": a["proposed"]})
    print(f"order {oid} in production; members accepted their shares")
    if args.stage == "voting":
        for g in args.groups:
            to_voting(c, oid, g)
