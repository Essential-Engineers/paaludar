"""Whole-order reconciliation, consent and reserve allocation against PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pytest
from sqlalchemy import select
from test_auth import LEAD1, LEAD3, OB, VIEWER, signin
from test_demo_journey import _demo_setup

from paaludar import scheduler, services
from paaludar.db import SessionLocal, settings
from paaludar.models import CallJob, Group, Order
from paaludar.seed import seed

DAY = "2026-12-01"
G = "SIM-SHG-01"
M, N = G + "-M02", G + "-M03"


def test_short_delivery_does_not_promise_the_full_order(real_auth):
    demo = _demo_setup()
    oid = demo.build("voting", demo.GROUPS, today=date.fromisoformat(DAY))
    ob = signin(OB)
    order = ob.get(f"/orders/{oid}").json()
    assert order["status"] == "partial"
    assert order["fulfilment"] == dict(sent=9000, rejected=40, accepted=8960, outstanding=1040,
                                       uncovered=1040, assigned=0, reserve=1000)
    draft = ob.post(f"/orders/{oid}/buyer-update", json={"day": DAY}).json()
    assert "1,040" in draft["message"] and "on track" not in draft["message"]
    assert draft["facts"]["accepted"] == "8,960"
    assert ob.get("/ledger/verify").json()["intact"]


@pytest.fixture
def order(real_auth, monkeypatch):
    monkeypatch.setattr(settings, "paaludar_demo", True)
    seed()
    ob, lead = signin(OB), signin(LEAD1)
    oid = ob.post("/orders", json={
        "federation_id": "SIM-CLF-01", "buyer": "Test buyer", "product": "embroidered bags", "trade": "embroidery",
        "quantity": 400, "price_per_piece": 4800, "material_per_piece": 1800, "due": "2026-12-25",
    }).json()["id"]
    url = f"/orders/{oid}"
    ob.post(url + "/quote", json={"daily_wage": 40000}).raise_for_status()
    ob.post(url + "/split", json={"today": DAY}).raise_for_status()
    with SessionLocal.begin() as s:  # only one group embroiders, so nothing is held back: hold back a tenth to test it
        o = s.get(Order, oid)
        assert o.reserve == 0
        o.reserve = 40
        next(x for x in o.shares if x.group_id == G).proposed = 360
    ob.post(url + "/split/approve", json={}).raise_for_status()
    lead.post(url + f"/groups/{G}/split", json={"today": DAY}).raise_for_status()
    for a in ob.get(url).json()["assignments"]:
        lead.post(f"/assignments/{a['id']}/respond", json={"accept": a["proposed"]}).raise_for_status()
    return ob, lead, oid


def plan(ob, oid, day=DAY):
    return ob.get("/dashboard/federation", params={"order_id": oid, "day": day}).json()["reserve_plan"]


def ahead(lead, oid, mid):
    lead.post(f"/orders/{oid}/checkins", json={"member_id": mid, "day": DAY, "made": 20}).raise_for_status()


def test_release_once_and_fulfil_in_full(order):
    ob, lead, oid = order
    url = f"/orders/{oid}"
    release = url + "/reserve/release"
    assert not plan(ob, oid)["offers"]
    ahead(lead, oid, M)
    preview = plan(ob, oid)
    assert preview["offers"] == [{"member": M, "group": G, "reserve_pieces": 40, "pieces": 42}]
    assert not plan(ob, oid, "2026-12-24")["offers"]
    assert lead.post(release, json=preview).status_code == 403
    assert signin(VIEWER).post(release, json=preview).status_code == 403
    changed = preview | {"offers": [preview["offers"][0] | {"pieces": 1000}]}
    assert ob.post(release, json=changed).status_code == 409
    other = signin(OB)
    with ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(lambda c: c.post(release, json=preview), [ob, other]))
    assert sorted(r.status_code for r in replies) == [200, 409]
    t = next(r for r in replies if r.status_code == 200).json()[0]
    assert plan(ob, oid)["pending"] == 40
    before = ob.get(url).json()
    assert before["reserve"] == 40 and before["shares"][0]["proposed"] == 360
    assert signin(LEAD3).post(f"/transfers/{t['id']}/respond", json={"accept": True, "day": DAY}).status_code == 403
    with SessionLocal.begin() as s:
        scheduler.plan_round(s, date.fromisoformat(DAY))
        assert s.scalar(select(CallJob.ref_id).where(CallJob.flow == "offer")) == t["id"]
    ob.post(url + "/moves", json={"today": DAY}).raise_for_status()
    view = lead.get("/dashboard/leader", params={"order_id": oid, "group_id": G, "day": DAY}).json()
    calls = next(x for x in view["members"] if x["id"] == M)["calls"]
    assert {"flow": "offer", "ref": t["id"], "pieces": 42, "giver": None} in calls
    call = lead.post("/calls", json={"order_id": oid, "member_id": M, "day": DAY, "flow": "offer",
                                    "ref_id": t["id"], "language": "en"}).json()
    assert "42 extra" in call["say"]
    lead.post(f"/calls/{call['call']}/input", json={"digits": "1"}).raise_for_status()
    assert lead.post(f"/transfers/{t['id']}/respond", json={"accept": True, "day": DAY}).status_code == 409
    after = ob.get(url).json()
    assert after["reserve"] == 0 and after["shares"][0]["proposed"] == 400
    assert sum(a["accepted"] for a in after["assignments"]) == sum(a["accepted"] for a in before["assignments"]) + 42
    for a in after["assignments"]:
        lead.post(url + "/handovers", json={"member_id": a["member"], "handed_in": a["accepted"],
                                            "passed": a["accepted"]}).raise_for_status()
    group = url + f"/groups/{G}"
    ob.post(group + "/receipt", json={"day": DAY, "sent": 400, "accepted": 400}).raise_for_status()
    assert ob.post(group + "/close", json={}).json()["order_status"] == "delivered"
    assert ob.get(url).json()["fulfilment"]["outstanding"] == 0
    assert "complete" in ob.post(url + "/buyer-update", json={"day": DAY}).json()["message"]
    assert ob.get("/ledger/verify").json()["intact"]


def test_decline_then_reoffer_and_handover(order):
    ob, lead, oid = order
    url = f"/orders/{oid}"
    ahead(lead, oid, M)
    original = ob.get(url).json()["assignments"]
    preview = plan(ob, oid)
    t = ob.post(url + "/reserve/release", json=preview).json()[0]
    lead.post(f"/transfers/{t['id']}/respond", json={"accept": False, "day": DAY}).raise_for_status()
    assert not plan(ob, oid)["offers"]
    assert ob.get(url).json()["assignments"] == original
    ahead(lead, oid, N)
    second = plan(ob, oid)
    assert [x["member"] for x in second["offers"]] == [N]
    assert ob.post(url + "/reserve/release", json=preview).status_code == 409
    t = ob.post(url + "/reserve/release", json=second).json()[0]
    lead.post(url + "/handovers", json={"member_id": N, "handed_in": 20, "passed": 20}).raise_for_status()
    assert lead.post(f"/transfers/{t['id']}/respond", json={"accept": True, "day": DAY}).status_code == 409
    assert plan(ob, oid)["pending"] == 0 and ob.get(url).json()["reserve"] == 40


def test_checking_capacity_and_absence_limit_offers(order):
    ob, lead, oid = order
    ahead(lead, oid, M)
    ahead(lead, oid, N)
    with SessionLocal.begin() as s:
        s.get(Group, G).checks_per_day = 1
    assert not plan(ob, oid)["offers"]
    with SessionLocal.begin() as s:
        s.get(Group, G).checks_per_day = 16
    offers = plan(ob, oid)["offers"]
    assert {o["member"] for o in offers} == {M, N}
    assert 0 < sum(o["reserve_pieces"] for o in offers) < 40
    lead.post(f"/orders/{oid}/absences", json={"member_id": M, "start": "2026-12-02",
                                               "days": 2, "reason": "other"}).raise_for_status()
    assert [x["member"] for x in plan(ob, oid)["offers"]] == [N]


def test_withdraw_only_unanswered_reserve(order):
    ob, lead, oid = order
    url = f"/orders/{oid}/reserve"
    ahead(lead, oid, M)
    ahead(lead, oid, N)
    a, b = ob.post(url + "/release", json=plan(ob, oid)).json()
    lead.post(f"/transfers/{a['id']}/respond", json={"accept": True, "day": DAY}).raise_for_status()
    assert ob.post(url + "/withdraw", json=[a["id"], b["id"]]).status_code == 409
    assert lead.post(url + "/withdraw", json=[b["id"]]).status_code == 403
    assert ob.post(url + "/withdraw", json=[b["id"]]).json()["withdrawn"] == b["reserve_pieces"]
    assert plan(ob, oid)["pending"] == 0
    assert ob.get(f"/orders/{oid}").json()["reserve"] == b["reserve_pieces"]
    assert lead.post(f"/transfers/{b['id']}/respond", json={"accept": True, "day": DAY}).status_code == 409


def test_an_order_only_one_group_can_make_keeps_nothing_back():
    """With nobody to run ahead of it, a reserve would leave the buyer a tenth short."""
    seed()
    with SessionLocal() as s:
        for g in s.query(Group).filter(Group.id != "SIM-SHG-02"):
            for m in g.members:
                m.trades = ["food"]
        o = Order(federation_id="SIM-CLF-01", buyer="B", product="cloth bag", trade="tailoring", quantity=100, price_per_piece=9000,
                  material_per_piece=3000, due=date.today() + timedelta(days=30), status="costed")
        s.add(o)
        s.flush()
        split = services.propose_group_split(s, o)
        assert split.shares == {"SIM-SHG-02": 100} and split.reserve == o.reserve == 0
        s.rollback()
