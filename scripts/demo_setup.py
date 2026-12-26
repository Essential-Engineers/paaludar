"""Reset the dev database to a demo state: simulated data, one cloth-bag order in production,
every member's share accepted. Prints the order id for calls and the simulator.

  uv run python scripts/demo_setup.py
  uv run python scripts/demo_setup.py --stage voting   # also: Hindi group delivered, payout vote open
  uv run python scripts/demo_setup.py --stage voting --groups SIM-SHG-03 SIM-SHG-01   # and a Kannada one
  uv run python scripts/demo_setup.py --stage deciding   # voting, and one approval short of a majority
  uv run python scripts/demo_setup.py --stage showcase   # deciding, the other groups' first counts, and buyers' requests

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
import random
import secrets
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from sqlalchemy import select

from paaludar import payouts, requests
from paaludar.api.access import guard, trusted_guard
from paaludar.api.main import app
from paaludar.core.payout import Vote
from paaludar.db import SessionLocal
from paaludar.models import Federation, Group, Member, Payout, Role, User
from paaludar.core import password
from paaludar.core.pin import hash_pin as pin_hash
from paaludar.core.money import rupees
from paaludar.core.schedule import IST
from paaludar.seed import DEMO_PASSWORD, SIM_PIN, seed

GROUPS = ("SIM-SHG-01", "SIM-SHG-02", "SIM-SHG-03", "SIM-SHG-04")  # SHG-03 speaks Hindi, the rest Kannada


def ok(r):
    r.raise_for_status()
    return r.json()


def material(c: TestClient, oid: int, fed: str, day: date, groups) -> None:
    """The federation has bought the cloth and thread and sent each group its part; the leaders have counted it."""
    url, office = f"/orders/{oid}", f"{fed}:office-bearer"
    view = lambda: ok(c.get("/dashboard/federation", params={"order_id": oid, "day": day.isoformat()}))["material"]  # noqa: E731
    for name, unit, each, price, supplier in (("Natural cotton cloth", "metre", 450, rupees(36), "Simulated Textile Mill"),
                                              ("Cotton thread", "reel", 20, rupees(25), "Simulated Trimmings Shop")):
        mid = ok(c.post(f"{url}/materials", json={"name": name, "unit": unit, "per_piece": each, "actor": office}))["id"]
        item = next(x for x in view()["items"] if x["id"] == mid)
        n = max(item["to_buy"], sum(g["suggest"] for g in item["groups"]))
        ok(c.post(f"{url}/materials/{mid}/bought", json={"amount": n, "good": n, "cost": n * price, "supplier": supplier, "actor": office}))
    items = view()["items"]
    for g in groups:
        amounts = {x["id"]: next(y["suggest"] for y in x["groups"] if y["id"] == g) for x in items}
        for move in ok(c.post(f"{url}/groups/{g}/material", json={"amounts": amounts, "actor": office}))["ids"]:
            n = next(a["amount"] for x in ok(c.get("/dashboard/leader", params={"order_id": oid, "group_id": g, "day": day.isoformat()}))["material"]["items"]
                     for a in x["arriving"] if a["id"] == move)
            ok(c.post(f"{url}/material-moves/{move}/received", json={"good": n, "actor": f"{g}-M01"}))


def first_pieces(c: TestClient, oid: int, but: tuple[str, ...] = ()) -> None:
    """Every member's first piece has passed, except the last two of each group in `but`: those wait for the leader."""
    for a in c.get(f"/orders/{oid}").json()["assignments"]:
        g, _, m = a["member"].rpartition("-M")
        if a["accepted"] and not (g in but and int(m) > 8):
            ok(c.post(f"/orders/{oid}/checks", json={"member_id": a["member"], "kind": "first", "actor": f"{g}-M01"}))


def to_voting(c: TestClient, oid: int, g: str) -> None:
    leader, fed = f"{g}-M01", "SIM-CLF-01:office-bearer"
    order = c.get(f"/orders/{oid}").json()
    passed = 0
    for a in order["assignments"]:
        if a["member"].startswith(g) and a["accepted"]:
            good = a["accepted"] - (4 if a["member"] == f"{g}-M03" else 0)
            passed += good
            c.post(f"/orders/{oid}/handovers", json={"member_id": a["member"], "handed_in": a["accepted"],
                                                     "passed": good, "leader": leader})
    if order["checked"]:
        look = next(x for x in ok(c.get("/dashboard/federation", params={"order_id": oid, "day": date.today().isoformat()}))["groups"] if x["id"] == g)["dispatch"]["look_at"]
        ok(c.post(f"/orders/{oid}/groups/{g}/dispatch-check", json={"looked_at": look, "actor": fed}))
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


# Two more simulated federations, so a buyer has a choice near them: (id, name, district, serves, office bearer's phone, groups)
MORE = (
    ("SIM-CLF-02", "Mysuru Cluster Level Federation (simulated)", "Mysuru", ["Chamarajanagara", "Kodagu"], "+919900000012",
     (("SIM-SHG-21", "Kaveri Mahila SHG", "Varuna", "tailoring", (18, 26)), ("SIM-SHG-22", "Belaku SHG", "Hunsur", "tailoring", (16, 24)),
      ("SIM-SHG-23", "Srushti SHG", "Nanjangud", "crafts", (10, 16)))),
    ("SIM-CLF-03", "Tumakuru Cluster Level Federation (simulated)", "Tumakuru", ["Bengaluru Rural", "Bengaluru Urban"], "+919900000013",
     (("SIM-SHG-31", "Siddaganga SHG", "Gubbi", "tailoring", (17, 25)), ("SIM-SHG-32", "Jnana Jyothi SHG", "Tiptur", "food", (30, 44)))),
)
NAMES = ("Ambika", "Bhavya", "Chaitra", "Divya", "Eshwari", "Gayathri", "Hamsa", "Jayanthi")


def more_federations() -> None:
    rng = random.Random(23_12)
    pin, pw = pin_hash(SIM_PIN), password.hash_password(DEMO_PASSWORD)
    n = 100
    with SessionLocal.begin() as s:
        first = s.get(Federation, "SIM-CLF-01")
        first.state, first.district, first.serves, first.listed = "Karnataka", "Mandya", ["Bengaluru Urban", "Ramanagara"], True
        for fid, name, district, serves, phone, groups in MORE:
            s.add(Federation(id=fid, name=name, state="Karnataka", district=district, serves=serves, listed=True))
            s.flush()
            s.add(User(phone=phone, name=f"Office bearer, {district} CLF", role=Role.OFFICE_BEARER, federation_id=fid, password_hash=pw, created_by="seed"))
            for gid, gname, village, trade, (lo, hi) in groups:
                g = Group(id=gid, federation_id=fid, name=gname, village=village, pass_rate_bp=9300, checks_per_day=260, delivered_orders=3,
                          leader_id=f"{gid}-M01", bank_account=f"77000{n:08d}", bank_ifsc="SIMB0000001")
                s.add(g)
                for i, who in enumerate(NAMES, 1):
                    n += 1
                    s.add(Member(id=f"{gid}-M{i:02d}", group_id=gid, name=who, phone=f"+9190000{n:05d}", language="kn", upi_id=f"sim{n}@testupi",
                                 declared_rate=hi + 4, measured_rate=rng.randint(lo, hi), pin_hash=pin, trades=[trade], reliability_bp=9200))
                s.flush()
                s.add(User(phone=s.get(Member, g.leader_id).phone, name=f"Ambika (leader, {gname})", role=Role.LEADER, member_id=g.leader_id,
                           password_hash=pw, created_by="seed"))
        requests.set_open(s, True, "seed")


def buyers(c: TestClient, day: date) -> None:
    """Three requests, each waiting at a different point: a call, a deposit, and a sample to approve."""
    def ask(fed: str, **x) -> tuple[str, int]:
        token = secrets.token_urlsafe(32)
        ok(c.post("/request/send", json={"token": token, "federation_id": fed, "state": "Karnataka", "trade": "tailoring", "sample": "hand",
                                         "consent": True, "seconds": 60} | x))
        return token, max(r["id"] for r in ok(c.get("/requests"))["requests"])

    def agree(token: str, rid: int, fed: str, note: str, material: int, **sheet) -> None:
        actor = f"{fed}:office-bearer"
        ok(c.post(f"/requests/{rid}/call", json={"text": note, "actor": actor}))
        ok(c.post(f"/requests/{rid}/offer", json={"sheet": sheet, "material_per_piece": material, "overhead_total": rupees(6_000),
                                                  "daily_wage": rupees(400), "actor": actor}))
        ok(c.post("/request/agree", json={"token": token, "version": 1}))

    far = (day + timedelta(days=60)).isoformat()
    bag = {"Size": "14 x 16 inch", "Cloth": "Natural cotton canvas", "Printing or logo": "Lotus logo in pink, one side"}
    token, rid = ask("SIM-CLF-02", contact="Simulated buyer A", organisation="Lotus Events (simulated)", phone="9900000101", kind="event",
                     place="Bengaluru", district="Mysuru", product="Cotton tote bag", quantity=1500, target_price=rupees(52), due=far, details=bag)
    agree(token, rid, "SIM-CLF-02", "Wants strong handles. Will check the first sample in hand.", rupees(20), product="Cotton tote bag", quantity=1500,
          price=rupees(56), due=far, details=bag, must=["Double-stitched handles", "Logo in the centre"], reject=["Loose threads", "Print off centre"])
    oid = ok(c.post(f"/requests/{rid}/confirm", json={"amount": rupees(56) * 600, "ref": "SIMULATED-UTR", "actor": "SIM-CLF-02:office-bearer"}))["order"]
    ok(c.post(f"/orders/{oid}/split", json={}))
    ok(c.post(f"/orders/{oid}/split/approve", json={"approver": "SIM-CLF-02:office-bearer"}))
    with (Path(__file__).parent / "demo_sample.jpg").open("rb") as f:
        ok(c.post(f"/orders/{oid}/rounds", files={"photo": ("sample.jpg", f)}, data={"by_hand": "true", "note": "Made by Kaveri Mahila SHG", "actor": "SIM-CLF-02:office-bearer"}))

    details = {"Size": "Adult, free size", "Cloth": "Khadi cotton", "Colour": "Indigo"}
    token, rid = ask("SIM-CLF-01", contact="Simulated buyer B", organisation="Green Table Cafes (simulated)", phone="9900000102", kind="company",
                     place="Bengaluru", district="Bengaluru Urban", product="Kitchen apron", quantity=600, target_price=rupees(120), due=far, details=details)
    agree(token, rid, "SIM-CLF-01", "Two front pockets. Happy with the date.", rupees(60), product="Kitchen apron", quantity=600, price=rupees(125),
          due=far, details=details | {"Pockets": "Two, in front"}, must=["Straps sewn twice"], reject=["Colour runs in water"])
    ask("SIM-CLF-01", contact="Simulated buyer C", organisation="Namma Hotel Group (simulated)", phone="9900000103", kind="event", place="Mysuru road, Bengaluru",
        district="Bengaluru Urban", product="Laundry bag", quantity=2000, target_price=rupees(60), due=far, preferred_group="SIM-SHG-02",
        details={"Size": "18 x 24 inch", "Cloth": "Unbleached cotton", "Handles, zips or buttons": "Drawstring"}, heard="Simulated trade fair")
    print("three simulated buyers' requests: a call to make, a deposit to record, a sample to approve")


def build(stage: str = "production", groups=("SIM-SHG-03",), today: date | None = None, with_buyers: bool = False) -> int:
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
        checked = c.get(f"/orders/{oid}").json()["checked"]
        if checked:
            material(c, oid, "SIM-CLF-01", day, GROUPS)
        for g in GROUPS:
            c.post(f"/orders/{oid}/groups/{g}/split", json={"leader": f"{g}-M01", "today": day.isoformat()})
        for a in c.get(f"/orders/{oid}").json()["assignments"]:
            c.post(f"/assignments/{a['id']}/respond", json={"accept": a["proposed"]})
        if checked:
            first_pieces(c, oid, tuple(g for g in GROUPS if g not in groups))
        print(f"order {oid} in production; members accepted their shares")
        if stage in ("voting", "deciding", "showcase"):
            for g in groups:
                to_voting(c, oid, g)
                if stage != "voting":
                    almost_approved(oid, g)
        if stage == "showcase":
            first_counts(c, oid, day, tuple(groups))
        if stage == "showcase" or with_buyers:
            more_federations()
            buyers(c, day)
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
    ap.add_argument("--buyers", action="store_true", help="also: two more federations and three buyers' requests (always in showcase)")
    args = ap.parse_args()
    build(args.stage, args.groups, with_buyers=args.buyers)
