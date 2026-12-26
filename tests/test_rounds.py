"""An order that ends short gets another round; one that is cancelled is settled fairly; the buyer sees one order."""

from datetime import date, timedelta

import pytest
from test_auth import LEAD1, LEAD3, OB, VIEWER, signin
from test_requests import PNG, TODAY, agreed, soon, view, web  # noqa: F401  (web is a fixture)

from paaludar.db import SessionLocal, settings
from paaludar.models import Member, Order
from paaludar.seed import seed

D, DAY, G = date(2026, 12, 1), "2026-12-01", "SIM-SHG-01"


@pytest.fixture
def demo(real_auth, monkeypatch):
    monkeypatch.setattr(settings, "paaludar_demo", True)
    seed()
    return signin(OB), signin(LEAD1)


def new_order(ob, quantity=100):
    oid = ob.post("/orders", json={"federation_id": "SIM-CLF-01", "buyer": "Test buyer", "product": "cloth bag", "quantity": quantity,
                                   "price_per_piece": 5000, "material_per_piece": 1500, "due": "2026-12-20"}).json()["id"]
    ob.post(f"/orders/{oid}/quote", json={"daily_wage": 40000}).raise_for_status()
    return oid


def start(ob, lead, oid, day=DAY):
    """Split, and every member of the first group says yes; other groups' leaders split and everyone agrees too."""
    url = f"/orders/{oid}"
    for path, body in (("/split", {"today": day}), ("/split/approve", {})):
        ob.post(url + path, json=body).raise_for_status()
    groups = [g["id"] for g in fed(ob, oid, day)["groups"]]
    with SessionLocal() as s:
        phones = {g: s.get(Member, f"{g}-M01").phone for g in groups}
    leads = {g: signin(phones[g]) for g in groups}
    for g, c in leads.items():
        c.post(f"{url}/groups/{g}/split", json={"today": day}).raise_for_status()
    for a in ob.get(url).json()["assignments"]:
        ob.post(f"/assignments/{a['id']}/respond", json={"accept": a["proposed"], "day": day}).raise_for_status()
    return leads


def fed(ob, oid, day=DAY):
    return ob.get("/dashboard/federation", params={"order_id": oid, "day": day}).json()


def deliver(ob, leads, oid, short=0, day=DAY):
    """Everyone hands in all she agreed to; the buyer accepts each group's share, less `short` in the first group."""
    url = f"/orders/{oid}"
    for a in ob.get(url).json()["assignments"]:
        if a["accepted"]:
            c = leads[a["member"].rsplit("-", 1)[0]]
            c.post(url + "/handovers", json={"member_id": a["member"], "handed_in": a["accepted"], "passed": a["accepted"]}).raise_for_status()
    for g in fed(ob, oid, day)["groups"]:
        n, short = max(g["share"] - short, 0), 0
        ob.post(f"{url}/groups/{g['id']}/receipt", json={"day": day, "sent": g["share"], "accepted": n}).raise_for_status()
        ob.post(f"{url}/groups/{g['id']}/close", json={}).raise_for_status()


def track(ob, oid):
    token = ob.post(f"/orders/{oid}/buyer-links", json={}).json()["path"].split("#")[1]
    return ob.post("/track/view", json={"token": token}).json()


def test_a_second_round_makes_the_missing_pieces(demo):
    ob, lead = demo
    oid = new_order(ob)
    leads = start(ob, lead, oid)
    assert ob.post(f"/orders/{oid}/next-round", json={"due": "2027-01-10", "day": DAY}).status_code == 409  # still being made
    ob.post(f"/orders/{oid}/buyer-payments", json={"amount": 200_000, "ref": "UTR1", "day": DAY}).raise_for_status()
    deliver(ob, leads, oid, short=5)
    v = fed(ob, oid)
    missing = v["family"]["missing"]
    assert v["order"]["status"] == "partial" and v["family"]["can_open"] and missing == 15  # a tenth held back, five refused
    page = track(ob, oid)
    assert page["progress"]["forecast"] == "missing" and page["progress"]["outstanding"] == 15

    assert lead.post(f"/orders/{oid}/next-round", json={"due": "2027-01-10"}).status_code == 403
    assert ob.post(f"/orders/{oid}/next-round", json={"due": "2026-12-02", "day": DAY}).status_code == 409
    r = ob.post(f"/orders/{oid}/next-round", json={"due": "2027-01-10", "day": DAY}).json()
    two = r["order"]
    assert r["quantity"] == 15 and ob.post(f"/orders/{oid}/next-round", json={"due": "2027-01-10", "day": DAY}).status_code == 409
    v = fed(ob, two)
    assert v["order"]["round"] == 2 and v["buyer"]["paid"] == 200_000 and v["order"]["status"] == "costed"
    assert {o["id"]: o["round"] for o in ob.get("/orders").json()}[two] == 2
    page = track(ob, oid)
    assert page["order"]["quantity"] == 100 and page["order"]["due"] == "2027-01-10"
    assert page["stage"].startswith("Second round") and page["progress"]["forecast"] == "next_round"
    # the same bank reference is one payment, whichever round it is entered on
    assert ob.post(f"/orders/{two}/buyer-payments", json={"amount": 5, "ref": "UTR1"}).status_code == 409

    leads = start(ob, lead, two)
    draft = ob.post(f"/orders/{two}/buyer-update", json={"day": DAY}).json()
    assert "second round" in draft["message"] and "would not be ready" not in draft["message"]
    assert fed(ob, two)["fulfilment"]["reserve"] == 0  # only the first round holds a tenth back
    deliver(ob, leads, two, short=1)
    assert fed(ob, two)["family"]["missing"] == 1
    three = ob.post(f"/orders/{two}/next-round", json={"due": "2027-01-20", "day": DAY}).json()["order"]
    leads = start(ob, lead, three)
    deliver(ob, leads, three)
    v, page = fed(ob, three), track(ob, three)
    assert v["order"]["status"] == "delivered" and v["family"]["missing"] == 0 and not v["family"]["can_cancel"]
    assert page["stage"] == "Delivered" and page["progress"]["accepted"] == 100
    assert page["payments"]["for_accepted"] == 500_000 and page["payments"]["balance"] == v["buyer"]["balance"] == 300_000
    assert ob.get("/ledger/verify").json()["intact"]


def test_cancelled_before_work_starts(demo):
    ob, lead = demo
    oid = new_order(ob)
    ob.post(f"/orders/{oid}/buyer-payments", json={"amount": 200_000, "ref": "UTR1"}).raise_for_status()
    body = {"by": "buyer", "reason": "The event was called off", "kept": 30_000}
    assert signin(VIEWER).post(f"/orders/{oid}/cancel", json=body).status_code == 403
    assert ob.post(f"/orders/{oid}/cancel", json=body | {"by": "federation"}).status_code == 409  # it keeps nothing then
    assert ob.post(f"/orders/{oid}/cancel", json=body | {"kept": 200_001}).status_code == 409
    assert ob.post(f"/orders/{oid}/cancel", json=body | {"reason": "  "}).status_code == 409
    f = ob.post(f"/orders/{oid}/cancel", json=body).json()
    assert f["cancelled"]["settled"] and f["money"]["owed_back"] == 170_000 and not f["can_cancel"]
    assert ob.post(f"/orders/{oid}/cancel", json=body).status_code == 409
    assert ob.post(f"/orders/{oid}/split", json={"today": DAY}).status_code == 409
    v, page = fed(ob, oid), track(ob, oid)
    assert v["stage"] is None and page["stage"] == "Cancelled" and page["cancelled"]["reason"] == "The event was called off"
    assert page["payments"]["owed_back"] == 170_000

    pay = {"amount": 170_001, "ref": "REF1"}
    assert ob.post(f"/orders/{oid}/refunds", json=pay).status_code == 409
    assert lead.post(f"/orders/{oid}/refunds", json=pay).status_code == 403
    assert ob.post(f"/orders/{oid}/refunds", json=pay | {"amount": 170_000}).json()["owed_back"] == 0
    assert track(ob, oid)["payments"]["received"][-1]["amount"] == -170_000


def test_ending_an_order_never_asks_the_buyer_for_more_than_they_paid(demo):
    ob, lead = demo
    oid = new_order(ob)
    leads = start(ob, lead, oid)
    deliver(ob, leads, oid, short=5)
    ob.post(f"/orders/{oid}/buyer-payments", json={"amount": 85 * 5000, "ref": "UTR1", "day": DAY}).raise_for_status()
    f = ob.post(f"/orders/{oid}/cancel", json={"by": "buyer", "reason": "Enough", "kept": 10_000}).json()
    assert (f["money"]["kept"], f["money"]["balance"], f["money"]["owed_back"], f["missing"]) == (0, 0, 0, 0)
    c = track(ob, oid)["cancelled"]
    assert c["part"] and c["settled"]


def test_cancelled_during_work_pays_for_finished_pieces(demo):
    ob, lead = demo
    oid = new_order(ob, 2000)
    url = f"/orders/{oid}"
    leads = start(ob, lead, oid)
    assert len(leads) > 1
    mine = [a for a in ob.get(url).json()["assignments"] if a["member"].startswith(G)]
    a, b = mine[1]["member"], mine[2]["member"]
    lead.post(url + "/checkins", json={"member_id": a, "day": DAY, "made": 10}).raise_for_status()
    lead.post(f"{url}/members/{b}/moves", json={"offers": {a: 1}, "day": DAY}).raise_for_status()
    ob.post(url + "/buyer-payments", json={"amount": 400_000, "ref": "UTR1"}).raise_for_status()
    with SessionLocal() as s:
        before = s.get(Member, a).reliability_bp, s.get(Member, b).reliability_bp
    f = ob.post(url + "/cancel", json={"by": "federation", "reason": "Too many members are ill"}).json()
    assert f["cancelled"] and not f["cancelled"]["settled"] and f["money"]["owed_back"] == 0  # known once the pieces are settled

    # nobody is asked for anything more
    assert lead.post(url + "/checkins", json={"member_id": a, "day": DAY, "made": 11}).status_code == 409
    assert lead.post(f"{url}/members/{a}/moves", json={"offers": {b: 1}, "day": DAY}).status_code == 409
    stages = {g["id"]: g["stage"]["stage"] for g in fed(ob, oid)["groups"]}
    assert stages.pop(G) == "making" and set(stages.values()) == {"stopped"}
    view = lead.get("/dashboard/leader", params={"order_id": oid, "group_id": G, "day": DAY}).json()
    assert view["stage"]["handovers_missing"] and len(view["stage"]["handovers_missing"]) == 1
    # she had finished two more than she had reported
    lead.post(url + "/handovers", json={"member_id": a, "handed_in": 12, "passed": 12}).raise_for_status()
    ob.post(f"{url}/groups/{G}/receipt", json={"day": DAY, "sent": 12, "accepted": 12}).raise_for_status()
    assert ob.post(f"{url}/groups/{G}/close", json={}).json()["order_status"] == "cancelled"
    assert fed(ob, oid)["family"]["money"]["owed_back"] == 400_000 - 12 * 5000
    # the women are paid as usual, and nobody's record suffers
    assert lead.post(f"{url}/groups/{G}/payout", json={}).json()["received"] == 60_000
    lead.post(f"{url}/groups/{G}/payout/vote", json={}).raise_for_status()
    with SessionLocal() as s:
        assert s.get(Member, a).reliability_bp >= before[0] and s.get(Member, b).reliability_bp == before[1]
    assert ob.post(url + "/refunds", json={"amount": 340_000, "ref": "R1"}).status_code == 200
    assert lead.get("/orders").json()[0]["status"] == "cancelled"
    feed = str(ob.get("/dashboard/federation/today", params={"order_id": oid, "day": TODAY.isoformat()}).json())
    assert "cancelled by the federation" in feed and "340" not in lead.get(
        "/dashboard/leader/today", params={"order_id": oid, "group_id": G, "day": TODAY.isoformat()}).text


def test_too_few_accepted_to_pay_for_material(demo):
    ob, lead = demo
    oid = new_order(ob)
    leads = start(ob, lead, oid)
    deliver(ob, leads, oid, short=10_000)
    g = fed(ob, oid)["groups"][0]
    assert g["stage"]["stage"] == "loss" and g["stage"]["lost_inr"] != "0"


def test_office_and_buyer_agree_on_what_is_owed(demo):
    ob, lead = demo
    oid = new_order(ob)
    leads = start(ob, lead, oid)
    deliver(ob, leads, oid)
    g = fed(ob, oid)["groups"][0]["id"]
    ob.post(f"/orders/{oid}/groups/{g}/buyer-deduction", json={"amount": 30_000, "reason": "late"}).raise_for_status()
    owed = fed(ob, oid)["buyer"]["balance"]
    assert owed == 90 * 5000 - 30_000 == track(ob, oid)["payments"]["balance"]
    ob.post(f"/orders/{oid}/buyer-payments", json={"amount": owed, "ref": "U1"}).raise_for_status()
    assert fed(ob, oid)["buyer"]["balance"] == 0


def test_an_extra_sample_needs_the_buyers_yes_and_leaders_see_the_photos(web):  # noqa: F811
    ob, lead = signin(OB), signin(LEAD1)
    t = agreed(web, ob, quantity=1000)[0]
    rid = ob.get("/requests").json()["requests"][0]["id"]
    web.post("/request/photo", data={"token": t}, files={"photo": ("a.png", PNG)}).raise_for_status()
    oid = ob.post(f"/requests/{rid}/confirm", json={"amount": 2_080_000, "ref": "U1"}).json()["order"]
    o = f"/orders/{oid}"
    ob.post(o + "/split", json={}).raise_for_status()
    ob.post(o + "/split/approve", json={}).raise_for_status()
    # the buyer still sees their photo, and so does a leader on this order, but nobody else's leader
    assert view(web, t)["photos"] == 1 and web.post("/request/see-photo", json={"token": t, "photo": 0}).content == PNG
    assert lead.get(o + "/buyer-photos/0").content == PNG and lead.get(o + "/buyer-photos/1").status_code == 404
    assert lead.get(o + f"/groups/{G}/sheet").json()["photos"] == 1
    if not any(g == "SIM-SHG-03" for g in ob.get("/orders").json()[0]["groups"]):
        assert signin(LEAD3).get(o + "/buyer-photos/0").status_code == 403

    pic = {"files": {"photo": ("s.png", PNG)}, "data": {"by_hand": "true"}}
    assert ob.post(o + "/rounds", files={"photo": ("s.png", b"hello")}, data={"by_hand": "true"}).status_code == 415
    assert ob.post(o + "/extra-sample", json={"text": "x"}).status_code == 409
    for k in (1, 2):
        ob.post(o + "/rounds", **pic).raise_for_status()
        web.post("/request/sample", json={"token": t, "round": k, "ok": False, "change": "Longer"}).raise_for_status()
    r = ob.post(o + "/rounds", **pic)
    assert r.status_code == 409 and "allow 2 samples" in r.json()["detail"]
    assert web.post("/request/extra-sample", json={"token": t}).status_code == 409
    ob.post(o + "/extra-sample", json={"text": "One more, you pay the courier."}).raise_for_status()
    assert view(web, t)["extra_ask"] == "One more, you pay the courier."
    assert ob.post(o + "/rounds", **pic).status_code == 409
    assert web.post("/request/extra-sample", json={"token": t}).json()["extra_ask"] is None
    ob.post(o + "/rounds", **pic).raise_for_status()

    # cancelling shows on the buyer's own page
    ob.post(o + "/cancel", json={"by": "buyer", "reason": "Changed plans", "kept": 0}).raise_for_status()
    v = view(web, t)
    assert v["stage"] == "Cancelled" and v["cancelled"]["reason"] == "Changed plans"
    assert web.post("/request/sample", json={"token": t, "round": 3, "ok": True}).status_code == 409


def test_a_later_round_keeps_the_sheet_and_skips_the_sample(web, monkeypatch):  # noqa: F811
    ob = signin(OB)
    t, rid = agreed(web, ob, quantity=1000)
    oid = ob.post(f"/requests/{rid}/confirm", json={"amount": 2_080_000, "ref": "U1"}).json()["order"]
    with SessionLocal.begin() as s:
        s.get(Order, oid).status = "partial"
    two = ob.post(f"/orders/{oid}/next-round", json={"due": soon(60)}).json()["order"]
    sheet = ob.get(f"/orders/{two}/sheet").json()
    assert sheet["request"] is None and sheet["sheet"]["must"] == ["Double-stitched handles"]
    assert view(web, t)["stage"].startswith("Second round") and TODAY + timedelta(days=60) > TODAY
