"""The federation buys the material for every group; the work is checked at each step; the buyer can report a fault."""

from datetime import datetime

import pytest
from test_auth import LEAD1, LEAD3, OB, VIEWER, signin
from test_requests import PNG, agreed, soon, view, web  # noqa: F401  (web is a fixture)
from test_rounds import DAY, G, deliver, fed

from paaludar import inspection, timeline
from paaludar.core.schedule import IST
from paaludar.db import SessionLocal, settings
from paaludar.models import Group, Member, Order
from paaludar.seed import seed


@pytest.fixture
def demo(real_auth, monkeypatch):
    monkeypatch.setattr(settings, "paaludar_demo", True)
    seed()
    return signin(OB), signin(LEAD1)


def order(ob, quantity=100, **kw):
    oid = ob.post("/orders", json={"federation_id": "SIM-CLF-01", "buyer": "Test buyer", "product": "cloth bag", "quantity": quantity, "checked": True,
                                   "price_per_piece": 5000, "material_per_piece": 1500, "due": "2026-12-20"} | kw).json()["id"]
    ob.post(f"/orders/{oid}/quote", json={"daily_wage": 40000}).raise_for_status()
    ob.post(f"/orders/{oid}/split", json={"today": DAY}).raise_for_status()
    ob.post(f"/orders/{oid}/split/approve", json={}).raise_for_status()
    return oid


def leaders(ob, oid):
    with SessionLocal() as s:
        return {g["id"]: signin(s.get(Member, f"{g['id']}-M01").phone) for g in fed(ob, oid)["groups"]}


def supply(ob, leads, oid, per_piece=600):
    """Cloth listed, bought, sent to every group and counted."""
    mid = ob.post(f"/orders/{oid}/materials", json={"name": "Cotton canvas", "unit": "metre", "per_piece": per_piece}).json()["id"]
    item = fed(ob, oid)["material"]["items"][0]
    ob.post(f"/orders/{oid}/materials/{mid}/bought", json={"amount": item["to_buy"] + 20, "good": item["to_buy"] + 20, "cost": 500_000, "supplier": "Mill"}).raise_for_status()
    for g in fed(ob, oid)["material"]["items"][0]["groups"]:
        ob.post(f"/orders/{oid}/groups/{g['id']}/material", json={"amounts": {mid: g["suggest"]}}).raise_for_status()
    for g, c in leads.items():
        for x in lead_view(c, oid, g)["material"]["items"][0]["arriving"]:
            c.post(f"/orders/{oid}/material-moves/{x['id']}/received", json={"good": x["amount"]}).raise_for_status()
    return mid


def split(ob, leads, oid, say_yes=True):
    for g, c in leads.items():
        c.post(f"/orders/{oid}/groups/{g}/split", json={"today": DAY}).raise_for_status()
    for a in ob.get(f"/orders/{oid}").json()["assignments"] if say_yes else []:
        ob.post(f"/assignments/{a['id']}/respond", json={"accept": a["proposed"], "day": DAY}).raise_for_status()
    return {a["member"]: a["accepted"] for a in ob.get(f"/orders/{oid}").json()["assignments"] if a["accepted"]}


def lead_view(c, oid, g=G):
    return c.get("/dashboard/leader", params={"order_id": oid, "group_id": g, "day": DAY}).json()


def member(c, oid, mid):
    return next(m for m in lead_view(c, oid, mid.rsplit("-", 1)[0])["members"] if m["id"] == mid)


def look(c, oid, mid, **kw):
    return c.post(f"/orders/{oid}/checks", json={"member_id": mid, "kind": "first"} | kw)


def hand_in(c, oid, mid, n, passed=None, **kw):
    return c.post(f"/orders/{oid}/handovers", json={"member_id": mid, "handed_in": n, "passed": n if passed is None else passed} | kw)


def test_no_work_starts_before_good_material_has_arrived(demo):
    ob, lead = demo
    oid = order(ob)
    url, g = f"/orders/{oid}", f"/orders/{oid}/groups/{G}"
    v = fed(ob, oid)
    assert v["material"]["list_it"] and v["steps"][2] == "ready" and v["groups"][0]["stage"] == v["groups"][0]["stage"] | {
        "stage": "material", "step": "ready", "who": "federation"}
    assert "not listed" in lead.post(f"{g}/split", json={"today": DAY}).json()["detail"]

    # only the office lists, buys and sends; only this group's leader counts
    cloth = {"name": "Cotton canvas", "unit": "metre", "per_piece": 600, "waste_bp": 500}
    assert lead.post(f"{url}/materials", json=cloth).status_code == 403 and signin(VIEWER).post(f"{url}/materials", json=cloth).status_code == 403
    mid = ob.post(f"{url}/materials", json=cloth).json()["id"]
    assert ob.post(f"{url}/materials", json=cloth | {"name": "cotton  Canvas"}).status_code == 409
    assert ob.post(f"{url}/materials", json=cloth | {"name": "Thread", "unit": "mile"}).status_code == 409
    thread = ob.post(f"{url}/materials", json={"name": "Thread", "unit": "reel", "per_piece": 20}).json()["id"]
    assert ob.delete(f"{url}/materials/{thread}").status_code == 200
    item = fed(ob, oid)["material"]["items"][0]
    mine = next(x for x in item["groups"] if x["id"] == G)
    pieces = fed(ob, oid)["material"]["pieces"]
    assert item["need"] == item["to_buy"] == -(-600 * pieces * 10_500 // 10_000_000) and mine["short"]

    # nothing can be sent before it is bought, and what doesn't match the sample is not stock
    assert ob.post(f"{g}/material", json={"amounts": {mid: 5}}).status_code == 409
    buy = {"amount": 100, "good": 101, "cost": 90_000, "supplier": "Mill"}
    assert ob.post(f"{url}/materials/{mid}/bought", json=buy).status_code == 409
    ob.post(f"{url}/materials/{mid}/bought", json=buy | {"good": 80}).raise_for_status()
    assert ob.delete(f"{url}/materials/{mid}").status_code == 409
    assert fed(ob, oid)["material"]["items"][0]["stock"] == 80 and fed(ob, oid)["material"]["spent"] == 90_000
    assert "you have 80 metres" in ob.post(f"{g}/material", json={"amounts": {mid: 81}}).json()["detail"]
    ob.post(f"{g}/material", json={"amounts": {mid: mine["suggest"]}}).raise_for_status()
    st = lead_view(lead, oid)
    assert st["stage"]["stage"] == "material" and st["stage"]["who"] == "leader"
    assert "confirm the cotton canvas" in lead.post(f"{g}/split", json={"today": DAY}).json()["detail"]

    # some of it is torn: she says so, still can't start, and the office sends more
    move = st["material"]["items"][0]["arriving"][0]
    got = f"{url}/material-moves/{move['id']}/received"
    assert signin(LEAD3).post(got, json={"good": 1}).status_code in (403, 409)
    assert "say what" in lead.post(got, json={"good": 3}).json()["detail"]
    lead.post(got, json={"good": 3, "note": "The rest is torn"}).raise_for_status()
    assert lead.post(got, json={"good": 3}).status_code == 409
    assert "does not have enough" in lead.post(f"{g}/split", json={"today": DAY}).json()["detail"]
    mine = next(x for x in fed(ob, oid)["material"]["items"][0]["groups"] if x["id"] == G)
    assert mine["problem"] == "The rest is torn" and mine["suggest"] == mine["need"] - 3 and G in fed(ob, oid)["material"]["send"]
    ob.post(f"{g}/material", json={"amounts": {mid: mine["suggest"]}}).raise_for_status()
    x = lead_view(lead, oid)["material"]["items"][0]["arriving"][0]
    lead.post(f"{url}/material-moves/{x['id']}/received", json={"good": x["amount"]}).raise_for_status()
    assert lead_view(lead, oid)["stage"]["stage"] == "share"
    made = split(ob, {G: lead}, oid)

    # handing out: never more than there is; giving some back to her leader is a smaller number
    item = lead_view(lead, oid)["material"]["items"][0]
    assert set(item["suggest"]) == set(made) and sum(item["suggest"].values()) <= item["left"]
    out = f"{g}/material/{mid}/hand-out"
    assert lead.post(out, json={"numbers": {k: 1000 for k in made}}).status_code == 409
    assert lead.post(out, json={"numbers": {"SIM-SHG-02-M01": 1}}).status_code == 409
    lead.post(out, json={"numbers": item["suggest"]}).raise_for_status()
    first = next(iter(made))
    lead.post(out, json={"numbers": {first: 1}}).raise_for_status()
    assert lead_view(lead, oid)["material"]["items"][0]["members"][first] == 1

    # a fault found later doesn't stop the work, but the office sees the group is short; leftovers go back into stock
    left = lead_view(lead, oid)["material"]["items"][0]["left"]
    lead.post(f"{g}/material/{mid}/faulty", json={"amount": left - 1, "note": "Colour runs"}).raise_for_status()
    assert G in {x["id"] for x in fed(ob, oid)["material"]["items"][0]["groups"] if x["short"]}
    stock = fed(ob, oid)["material"]["items"][0]["stock"]
    assert lead.post(f"{g}/material/{mid}/return", json={"amount": 2}).status_code == 409
    lead.post(f"{g}/material/{mid}/return", json={"amount": 1}).raise_for_status()
    assert fed(ob, oid)["material"]["items"][0]["stock"] == stock + 1
    assert ob.post(f"{g}/advance", json={"amount": 100}).status_code == 409 and not fed(ob, oid)["groups"][0]["advance"]["can_offer"]
    assert ob.get("/ledger/verify").json()["intact"]


def test_first_piece_rework_and_midway(demo):
    ob, lead = demo
    oid = order(ob, 1000)
    leads = leaders(ob, oid)
    supply(ob, leads, oid)
    made = split(ob, leads, oid)
    a = max((k for k in made if k.startswith(G)), key=made.get)
    n = made[a]
    assert n >= inspection.MIDWAY_FROM
    assert member(lead, oid, a)["pieces"]["first"] is None
    assert "check her first piece" in hand_in(lead, oid, a, n).json()["detail"]
    assert look(lead, oid, a, kind="middle", pieces=3).status_code == 409
    assert "say what she needs" in look(lead, oid, a, faulty=1).json()["detail"]
    assert look(lead, oid, a, faulty=1, note="Handle too short").json()["decision"] == "rework"
    assert "Handle too short" in hand_in(lead, oid, a, n).json()["detail"]
    assert look(lead, oid, a).json()["decision"] == "pass" and look(lead, oid, a).status_code == 409

    # midway comes up at half her number, and rework is followed up
    assert not member(lead, oid, a)["pieces"]["midway_due"]
    lead.post(f"/orders/{oid}/checkins", json={"member_id": a, "day": DAY, "made": -(-n // 2)}).raise_for_status()
    assert member(lead, oid, a)["pieces"]["midway_due"]
    assert look(lead, oid, a, kind="middle", pieces=n + 1).status_code == 409
    look(lead, oid, a, kind="middle", pieces=4, faulty=1, note="Loose threads").raise_for_status()
    st = member(lead, oid, a)["pieces"]
    assert st["open"] and st["first"] == "passed" and not st["midway_due"]
    assert "Loose threads" in hand_in(lead, oid, a, n).json()["detail"]
    look(lead, oid, a, kind="middle", pieces=4).raise_for_status()
    # a photo nobody has answered holds her pieces too
    ob.post(f"/orders/{oid}/sample", files={"photo": ("s.png", PNG)}).raise_for_status()
    q = lead.post(f"/orders/{oid}/photos", data={"member_id": a}, files={"photo": ("p.png", PNG)}).json()["id"]
    assert "waits for your answer" in hand_in(lead, oid, a, n).json()["detail"]
    lead.post(f"/quality/{q}/decide", json={"decision": "pass"}).raise_for_status()
    # pieces the cloth spoiled are named among the failed ones
    assert hand_in(lead, oid, a, n, n - 1, material_faults=2).status_code == 409
    hand_in(lead, oid, a, n, n - 1, material_faults=1).raise_for_status()
    assert look(lead, oid, a, kind="middle", pieces=1).status_code == 409


def through(ob, leads, oid, made, faults=0):
    """Every first piece passes and everyone hands in; the first member's `faults` were the cloth's fault."""
    for i, (k, n) in enumerate(made.items()):
        c, bad = leads[k.rsplit("-", 1)[0]], faults if i == 0 else 0
        look(c, oid, k).raise_for_status()
        hand_in(c, oid, k, n, n - bad, material_faults=bad).raise_for_status()


def test_the_batch_goes_back_when_too_many_are_faulty(demo):
    ob, lead = demo
    oid = order(ob)
    leads = leaders(ob, oid)
    supply(ob, leads, oid)
    made = split(ob, leads, oid)
    mine = {k: n for k, n in made.items() if k.startswith(G)}
    g, a = f"/orders/{oid}/groups/{G}", next(iter(mine))
    assert ob.post(f"{g}/dispatch-check", json={"looked_at": 8}).status_code == 409  # not everyone has handed in
    through(ob, leads, oid, made)
    with SessionLocal() as s:
        lines = [x["text"] for x in timeline.today(s, s.get(Order, oid), datetime.now(IST).date(), G)]
    assert f"In Sri Lakshmi SHG, the first pieces of {len(mine)} members passed the check." in lines
    group = lambda: next(x for x in fed(ob, oid)["groups"] if x["id"] == G)  # noqa: E731
    lot = sum(mine.values())
    assert group()["stage"]["stage"] == "inspect" and group()["dispatch"]["look_at"] == inspection.to_look_at(lot)
    take = {"day": DAY, "sent": 1, "accepted": 1}
    assert "before they are sent" in ob.post(f"{g}/receipt", json=take).json()["detail"]
    check = {"looked_at": inspection.to_look_at(lot), "faulty": {a: 2}, "note": "Handles come off"}
    assert lead.post(f"{g}/dispatch-check", json=check).status_code == 403
    for wrong in ({"looked_at": 1}, {"looked_at": lot + 1}, {"faulty": {"SIM-SHG-02-M01": 1}}, {"faulty": {a: 999}}, {"note": ""}):
        assert ob.post(f"{g}/dispatch-check", json=check | wrong).status_code == 409, wrong
    assert ob.post(f"{g}/dispatch-check", json=check).json() == {"ok": False, "lot": lot - 2}

    # back with the leader: she mends, counts again, and the federation looks once more
    v = lead_view(lead, oid)
    assert v["stage"]["stage"] == "fixing" and v["dispatch"]["last"]["note"] == "Handles come off" and v["dispatch"]["last"]["whose"][0]["pieces"] == 2
    assert "sent back" in ob.post(f"{g}/receipt", json=take).json()["detail"]
    assert ob.post(f"{g}/dispatch-check", json=check).status_code == 409
    hand_in(lead, oid, a, mine[a]).raise_for_status()
    lead.post(f"{g}/dispatch-fixed", json={}).raise_for_status()
    assert lead.post(f"{g}/dispatch-fixed", json={}).status_code == 409
    assert ob.post(f"{g}/dispatch-check", json={"looked_at": check["looked_at"]}).json() == {"ok": True, "lot": lot}
    assert group()["stage"]["stage"] == "receipt" and group()["bundles"][0]["label"] == f"{oid}-01-M01"
    hand_in(lead, oid, a, mine[a], mine[a] - 1).raise_for_status()  # counted again: the check no longer fits
    assert group()["stage"]["stage"] == "inspect"
    ob.post(f"{g}/dispatch-check", json={"looked_at": check["looked_at"]}).raise_for_status()
    n = min(group()["share"], lot - 1)
    ob.post(f"{g}/receipt", json={"day": DAY, "sent": n, "accepted": n - 1, "tagged": {a: 1}}).raise_for_status()
    ob.post(f"{g}/close", json={}).raise_for_status()
    assert ob.get("/ledger/verify").json()["intact"]


def test_pieces_spoiled_by_the_cloth_are_not_held_against_the_group(demo):
    ob, lead = demo
    got = []
    for faults in (0, 2):
        seed()
        ob, lead = signin(OB), signin(LEAD1)
        oid = order(ob)
        leads = leaders(ob, oid)
        supply(ob, leads, oid)
        made = split(ob, leads, oid)
        through(ob, leads, oid, made, faults)
        g = next(x for x in fed(ob, oid)["groups"] if x["id"] == G)
        ob.post(f"/orders/{oid}/groups/{G}/dispatch-check", json={"looked_at": g["dispatch"]["look_at"]}).raise_for_status()
        n = min(g["passed"], g["share"])
        ob.post(f"/orders/{oid}/groups/{G}/receipt", json={"day": DAY, "sent": n, "accepted": n}).raise_for_status()
        ob.post(f"/orders/{oid}/groups/{G}/close", json={}).raise_for_status()
        p = lead.post(f"/orders/{oid}/groups/{G}/payout", json={}).json()
        with SessionLocal() as s:
            got.append((p["material"], s.get(Group, G).pass_rate_bp, sum(k_n for k, k_n in made.items() if k.startswith(G))))
    (m0, r0, k0), (m2, r2, k2) = got
    assert k0 == k2 and m0 == k0 * 1500 and m2 == (k0 - 2) * 1500 and r0 == r2


def test_a_later_round_has_the_same_list_and_its_own_material(demo):
    ob, lead = demo
    oid = order(ob)
    leads = leaders(ob, oid)
    supply(ob, leads, oid)
    made = split(ob, leads, oid)
    for k in made:
        look(leads[k.rsplit("-", 1)[0]], oid, k).raise_for_status()
    for k, n in made.items():
        hand_in(leads[k.rsplit("-", 1)[0]], oid, k, n).raise_for_status()
    for g in fed(ob, oid)["groups"]:
        ob.post(f"/orders/{oid}/groups/{g['id']}/dispatch-check", json={"looked_at": g["dispatch"]["look_at"]}).raise_for_status()
    deliver(ob, leads, oid)
    two = ob.post(f"/orders/{oid}/next-round", json={"due": "2027-01-10", "day": DAY}).json()["order"]
    ob.post(f"/orders/{two}/split", json={"today": DAY}).raise_for_status()
    ob.post(f"/orders/{two}/split/approve", json={}).raise_for_status()
    v = fed(ob, two)
    assert v["order"]["checked"] and [x["name"] for x in v["material"]["items"]] == ["Cotton canvas"] and v["material"]["buy"]
    assert v["groups"][0]["stage"]["stage"] == "material"


def test_a_cancelled_order_asks_for_no_first_pieces(demo):
    ob, lead = demo
    oid = order(ob)
    leads = leaders(ob, oid)
    mid = supply(ob, leads, oid)
    made = split(ob, leads, oid)
    a = next(k for k in made if k.startswith(G))
    lead.post(f"/orders/{oid}/checkins", json={"member_id": a, "day": DAY, "made": 3}).raise_for_status()
    ob.post(f"/orders/{oid}/cancel", json={"by": "federation", "reason": "Too late"}).raise_for_status()
    hand_in(lead, oid, a, 3).raise_for_status()
    g = f"/orders/{oid}/groups/{G}"
    assert "before they are sent" in ob.post(f"{g}/receipt", json={"day": DAY, "sent": 3, "accepted": 3}).json()["detail"]
    ob.post(f"{g}/dispatch-check", json={"looked_at": 3}).raise_for_status()
    ob.post(f"{g}/receipt", json={"day": DAY, "sent": 3, "accepted": 3}).raise_for_status()
    ob.post(f"{g}/close", json={}).raise_for_status()
    assert fed(ob, oid)["order"]["status"] == "cancelled"
    lead.post(f"{g}/material/{mid}/return", json={"amount": 1}).raise_for_status()  # cloth still comes back
    assert ob.post(f"{g}/material", json={"amounts": {mid: 1}}).status_code == 409


def test_orders_from_before_carry_on_without_the_steps(demo):
    ob, lead = demo
    oid = order(ob, checked=False)
    v = fed(ob, oid)
    assert v["material"] is None and "ready" not in v["steps"] and v["groups"][0]["stage"]["stage"] == "share"
    assert ob.post(f"/orders/{oid}/materials", json={"name": "Cloth", "unit": "metre", "per_piece": 600}).status_code == 409


def test_the_buyer_reports_a_fault_with_its_label(web, monkeypatch):  # noqa: F811
    monkeypatch.setattr(inspection, "FOR_NEW_ORDERS", True)
    ob = signin(OB)
    t, rid = agreed(web, ob)
    oid = ob.post(f"/requests/{rid}/confirm", json={"amount": 2_080_000, "ref": "UTR1"}).json()["order"]
    url = f"/orders/{oid}"
    for path in ("/split", "/split/approve"):
        ob.post(url + path, json={}).raise_for_status()
    cloth = ob.post(f"{url}/materials", json={"name": "Canvas", "unit": "metre", "per_piece": 500}).json()["id"]
    buy = {"amount": 900, "good": 900, "cost": 0, "supplier": "Mill"}
    assert "approves the sample" in ob.post(f"{url}/materials/{cloth}/bought", json=buy).json()["detail"]
    assert fed(ob, oid, soon(0))["material"]["waits"]
    ob.post(url + "/rounds", files={"photo": ("s.png", PNG)}, data={"by_hand": "true"}).raise_for_status()
    web.post("/request/sample", json={"token": t, "round": 1, "ok": True}).raise_for_status()
    ob.post(f"{url}/materials/{cloth}/bought", json=buy).raise_for_status()
    leads = leaders(ob, oid)
    for g, c in leads.items():
        ob.post(f"{url}/groups/{g}/copy-sent").raise_for_status()
        for step in ("copy-received", "understood"):
            c.post(f"{url}/groups/{g}/{step}").raise_for_status()
        need = next(x for x in fed(ob, oid, soon(0))["material"]["items"][0]["groups"] if x["id"] == g)
        ob.post(f"{url}/groups/{g}/material", json={"amounts": {cloth: need["suggest"]}}).raise_for_status()
        x = lead_view(c, oid, g)["material"]["items"][0]["arriving"][0]
        c.post(f"{url}/material-moves/{x['id']}/received", json={"good": x["amount"]}).raise_for_status()
        c.post(f"{url}/groups/{g}/split", json={}).raise_for_status()
    for a in ob.get(url).json()["assignments"]:
        ob.post(f"/assignments/{a['id']}/respond", json={"accept": a["proposed"]}).raise_for_status()
    made = {a["member"]: a["accepted"] for a in ob.get(url).json()["assignments"] if a["accepted"]}

    bad = {"token": t, "pieces": "2", "reason": "Print off centre", "label": f"{oid} 01 m01"}
    assert not view(web, t)["can_report"] and web.post("/request/report", data=bad).status_code == 409
    through(ob, leads, oid, made)
    ob.post(f"{url}/groups/{G}/dispatch-check", json={"looked_at": 50}).raise_for_status()
    assert view(web, t)["can_report"]
    assert web.post("/request/report", data=bad, files={"photo": ("a.png", b"no")}).status_code == 415
    assert web.post("/request/report", data=bad | {"pieces": "5000"}).status_code == 409
    v = web.post("/request/report", data=bad, files={"photo": ("a.png", PNG)}).json()
    assert v["reports"][0]["photo"] and v["reports"][0]["answer"] is None and "whose" not in str(v)
    assert web.post("/request/see-photo", json={"token": t, "report": v["reports"][0]["id"]}).content == PNG
    r = fed(ob, oid, soon(0))["reports"][0]
    assert r["whose"] == "Lakshmi, Sri Lakshmi SHG" and ob.get(f"{url}/reports/{r['id']}/photo").content == PNG
    assert leads[G].get(f"{url}/reports/{r['id']}/photo").status_code == 403
    ob.post(f"{url}/reports/{r['id']}/answer", json={"text": "We will replace them"}).raise_for_status()
    assert view(web, t)["reports"][0]["answer"] == "We will replace them"
    token = ob.post(f"{url}/buyer-links", json={}).json()["path"].split("#")[1]
    page = ob.post("/track/view", json={"token": token}).json()
    assert page["checks"] == {"first_pieces": len(made), "looked_at": 50, "set_aside": 0} and "SIM-SHG" not in str(page)
    for _ in range(inspection.OPEN_REPORTS):
        web.post("/request/report", data=bad).raise_for_status()
    assert web.post("/request/report", data=bad).status_code == 409


def test_whole_reels_are_enough_for_every_group(demo):
    ob, _ = demo
    oid = order(ob)
    ob.post(f"/orders/{oid}/materials", json={"name": "Thread", "unit": "reel", "per_piece": 20}).raise_for_status()
    item = fed(ob, oid)["material"]["items"][0]
    assert item["to_buy"] >= sum(g["suggest"] for g in item["groups"]) > 0
