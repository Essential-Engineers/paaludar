"""SIMULATED demo data: 1 federation, 4 tailoring SHGs (40 members) and 1 food-processing SHG (8 members).
Not real people. The food group shows the trade filter: a bag order leaves it out, and the tailoring
groups' numbers are the same as before it was added.

Run: uv run python -m paaludar.seed
"""

import random

from sqlalchemy import select

from . import reset_guard
from .core import password, pin
from .db import SessionLocal, engine, init_db, settings
from .models import Federation, Group, Member, Role, User
from .services import record

FIRST_NAMES = [
    "Lakshmi", "Savitha", "Geetha", "Kavya", "Shobha", "Manjula", "Rekha", "Asha", "Nagamma", "Pushpa",
    "Sunanda", "Bhagya", "Roopa", "Shanthamma", "Vani", "Yashoda", "Kamala", "Hema", "Jyothi", "Padma",
    "Sarojamma", "Leela", "Chandrika", "Mamatha", "Usha", "Radha", "Sumitra", "Gowramma", "Anitha", "Meena",
    "Shilpa", "Deepa", "Sudha", "Parvathi", "Rathna", "Shwetha", "Indira", "Lalitha", "Nirmala", "Vasantha",
]
FOOD_NAMES = ["Girija", "Sharada", "Prema", "Bharathi", "Kusuma", "Mangala", "Nalini", "Revathi"]

# (id, name, village, pass rate bp, leader checks/day, delivered orders, base rate range, language)
GROUPS = [
    ("SIM-SHG-01", "Sri Lakshmi SHG", "Hosahalli", 9600, 300, 6, (18, 26), "kn"),
    ("SIM-SHG-02", "Chamundeshwari SHG", "Kodihalli", 9400, 280, 4, (16, 24), "kn"),
    ("SIM-SHG-03", "Durga Mahila SHG", "Bettadapura", 9200, 260, 3, (15, 22), "hi"),
    ("SIM-SHG-04", "Navachethana SHG", "Malavalli", 9000, 200, 0, (12, 20), "kn"),
]
# pickles and papad, in packs a day; members of SIM-SHG-01 M02 to M04 also embroider
FOOD_GROUP = ("SIM-SHG-05", "Annapoorna SHG", "Maddur", 9500, 500, 3, (30, 45), "kn")
EMBROIDERERS = ("SIM-SHG-01-M02", "SIM-SHG-01-M03", "SIM-SHG-01-M04")


def _account(i: int, n: int) -> dict:
    """M04 of each group has only a bank account; M05's UPI ID is one the simulated payer fails
    (see payers.SimulatedPayer), so the demo shows a failed payment being fixed and retried."""
    if i == 4:
        return {"upi_id": None, "bank_account": f"9100{n:08d}", "bank_ifsc": "SIMB0000001"}
    return {"upi_id": f"failure{n:02d}@testupi" if i == 5 else f"sim{n:02d}@testupi"}


def _group_account(k: int) -> dict:
    """The group's own account, for its group fund. SIM-SHG-04's ends in 0000, which the simulated
    payer fails, so a failed group-fund transfer can be shown too."""
    return {"bank_account": f"7700000{k}" + ("0000" if k == 4 else f"{k:04d}"), "bank_ifsc": "SIMB0000001"}


SIM_PIN = "1234"  # every simulated member; real members set theirs at onboarding
DEMO_PASSWORD = "paaludar-demo"  # every seeded dashboard account; real accounts get their own


def seed() -> None:
    reset_guard.check(settings, engine)  # drops every table: only on a developer's machine or the demo
    init_db(drop=True)
    reset_guard.clear_uploads(settings)
    rng = random.Random(8_1)
    sim_pin = pin.hash_pin(SIM_PIN)  # hashed once: PBKDF2 is slow on purpose
    with SessionLocal.begin() as s:
        fed = Federation(id="SIM-CLF-01", name="Mandya Cluster Level Federation (simulated)")
        s.add(fed)
        n = 0
        for k, (gid, gname, village, pass_bp, checks, delivered, (lo, hi), lang) in enumerate(GROUPS, 1):
            g = Group(id=gid, federation_id=fed.id, name=gname, village=village,
                      pass_rate_bp=pass_bp, checks_per_day=checks, delivered_orders=delivered,
                      **_group_account(k))
            s.add(g)
            for i in range(10):
                n += 1
                declared = rng.randint(lo, hi) + 6  # people over-declare
                measured = None if delivered == 0 else rng.randint(lo, hi)
                m = Member(
                    id=f"{gid}-M{i + 1:02d}", group_id=gid, name=FIRST_NAMES[n - 1],
                    phone=f"+9190000{n:05d}", language=lang, **_account(i + 1, n),
                    declared_rate=declared, measured_rate=measured, pin_hash=sim_pin,
                    reliability_bp=9000 if delivered == 0 else rng.randint(8200, 9800),
                )
                s.add(m)
            g.leader_id = f"{gid}-M01"
        for mid in EMBROIDERERS:
            s.get(Member, mid).trades = ["tailoring", "embroidery"]
        # its own random numbers, so the tailoring groups' members are exactly as before
        food = random.Random(5)
        gid, gname, village, pass_bp, checks, delivered, (lo, hi), lang = FOOD_GROUP
        g = Group(id=gid, federation_id=fed.id, name=gname, village=village, pass_rate_bp=pass_bp,
                  checks_per_day=checks, delivered_orders=delivered, **_group_account(5))
        s.add(g)
        for i, name in enumerate(FOOD_NAMES):
            n += 1
            s.add(Member(id=f"{gid}-M{i + 1:02d}", group_id=gid, name=name, phone=f"+9190000{n:05d}", language=lang,
                         upi_id=f"sim{n:02d}@testupi", declared_rate=food.randint(lo, hi) + 6,
                         measured_rate=food.randint(lo, hi), pin_hash=sim_pin, trades=["food"],
                         reliability_bp=food.randint(8600, 9800)))
        g.leader_id = f"{gid}-M01"
        s.flush()
        pw = password.hash_password(DEMO_PASSWORD)
        s.add_all([
            User(phone="+919900000001", name="Platform admin", role=Role.ADMIN, password_hash=pw, created_by="seed"),
            User(phone="+919900000002", name="Office bearer, Mandya CLF", role=Role.OFFICE_BEARER,
                 federation_id=fed.id, password_hash=pw, created_by="seed"),
            User(phone="+919900000003", name="Auditor, Mandya CLF", role=Role.VIEWER, federation_id=fed.id,
                 password_hash=pw, created_by="seed"),
        ])
        for g in s.scalars(select(Group).where(Group.federation_id == fed.id).order_by(Group.id)):
            leader = s.get(Member, g.leader_id)
            s.add(User(phone=leader.phone, name=f"{leader.name} (leader, {g.name})", role=Role.LEADER,
                       member_id=leader.id, password_hash=pw, created_by="seed"))
        s.flush()
        record(s, "seed", "system", {"simulated": True, "federation": fed.id, "groups": len(GROUPS) + 1, "members": n})
    print(f"seeded {len(GROUPS) + 1} simulated SHGs, {n} simulated members, {len(GROUPS) + 4} dashboard accounts "
          f"(password: {DEMO_PASSWORD})")


if __name__ == "__main__":
    seed()
