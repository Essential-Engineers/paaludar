"""A buyer's request, from the public form to work starting, through the real sign-in and scope checks."""

import io
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from test_auth import ADMIN, LEAD1, OB, VIEWER, signin

from paaludar import requests
from paaludar.api import requests as api
from paaludar.api.main import app
from paaludar.core.schedule import IST
from paaludar.db import SessionLocal, settings
from paaludar.models import BuyerRequest, Event, Federation, Group, Order
from paaludar.seed import seed

FED, OTHER = "SIM-CLF-01", "SIM-CLF-02"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 40
TODAY = datetime.now(IST).date()


def soon(days):
    return (TODAY + timedelta(days=days)).isoformat()


@pytest.fixture
def web(real_auth, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    api._seen.clear()
    seed()
    with SessionLocal.begin() as s:
        f = s.get(Federation, FED)
        f.state, f.district, f.serves, f.listed = "Karnataka", "Mandya", ["Bengaluru Urban"], True
        s.add(Federation(id=OTHER, name="Another federation (simulated)"))
        requests.set_open(s, True, "test")
    return TestClient(app)


def form(**kw):
    return {"token": secrets.token_urlsafe(32), "federation_id": FED, "contact": "Asha Rao", "organisation": "Lotus Events",
            "phone": "98450 12345", "place": "12 MG Road, Bengaluru", "kind": "event", "state": "Karnataka", "district": "Bangalore",
            "product": "Cotton tote bag", "trade": "tailoring", "details": {"Size": "14 x 16 inch", "Colour": ""}, "quantity": 1000,
            "target_price": 5000, "due": soon(45), "sample": "hand", "consent": True, "seconds": 40} | kw


def send(web, **kw):
    f = form(**kw)
    r = web.post("/request/send", json=f)
    assert r.status_code == 200, r.text
    return f["token"]


SHEET = {"product": "Cotton tote bag", "quantity": 1000, "price": 5200, "due": soon(45), "details": {"Size": "14 x 16 inch"},
         "must": ["Double-stitched handles"], "reject": ["Print off centre"]}


def offer(ob, rid, **kw):
    return ob.post(f"/requests/{rid}/offer", json={"sheet": SHEET | kw, "material_per_piece": 1800, "daily_wage": 40000})


def agreed(web, ob, **kw):
    t = send(web, **kw)
    rid = ob.get("/requests").json()["requests"][0]["id"]
    ob.post(f"/requests/{rid}/call", json={"text": "Spoke to Asha"}).raise_for_status()
    offer(ob, rid).raise_for_status()
    web.post("/request/agree", json={"token": t, "version": 1}).raise_for_status()
    return t, rid


def view(web, t):
    return web.post("/request/view", json={"token": t}).json()


def test_from_the_form_to_the_first_split(web):
    ob, lead = signin(OB), signin(LEAD1)
    found = web.post("/request/find", json={"state": "Karnataka", "district": "Bangalore", "trade": "tailoring"}).json()
    assert [f["id"] for f in found] == [FED] and found[0]["near"] == 1 and len(found[0]["groups"]) == 4
    t = send(web, preferred_group="SIM-SHG-02")
    v = view(web, t)
    assert v["status"] == "new" and v["federation"]["district"] == "Mandya" and v["details"] == {"Size": "14 x 16 inch"}
    r = ob.get("/requests").json()["requests"][0]
    url = f"/requests/{r['id']}"
    assert r["phone"] == "+919845012345" and r["preferred"] == "Chamundeshwari SHG"
    check = ob.get(url).json()["check"]
    assert check["enough"] and check["total"] == sum(g["pieces"] for g in check["groups"])

    # nothing can be offered before the call, and nothing agreed while a question is open
    assert offer(ob, r["id"]).status_code == 409
    assert web.post("/request/photo", data={"token": t}, files={"photo": ("a.png", PNG)}).status_code == 409
    ob.post(url + "/call", json={"text": "Wants a zip? To check."}).raise_for_status()
    assert web.post("/request/photo", data={"token": t}, files={"photo": ("a.png", b"<html>")}).status_code == 415
    assert web.post("/request/photo", data={"token": t}, files={"photo": ("a.png", PNG)}).json()["photos"] == 1
    assert ob.get(url + "/photos/0").content == PNG
    offer(ob, r["id"], open=["Zip or no zip?"]).raise_for_status()
    assert "still open" in web.post("/request/agree", json={"token": t, "version": 1}).json()["detail"]
    offer(ob, r["id"]).raise_for_status()
    assert "changed the terms" in web.post("/request/agree", json={"token": t, "version": 1}).json()["detail"]
    sheet = view(web, t)["offer"]["sheet"]
    assert (sheet["total"], sheet["deposit"], sheet["balance_days"]) == (5_200_000, 2_080_000, 7)
    assert "material" not in str(view(web, t)) and "Wants a zip" not in str(view(web, t))
    assert ob.post(url + "/confirm", json={"amount": 2_080_000, "ref": "UTR1"}).status_code == 409  # not agreed yet
    assert web.post("/request/agree", json={"token": t, "version": 2}).json()["status"] == "agreed"

    # the deposit makes the order, already costed, with the payment on it
    assert ob.post(url + "/confirm", json={"amount": 2_079_999, "ref": "UTR1"}).status_code == 409
    oid = ob.post(url + "/confirm", json={"amount": 2_080_000, "ref": "UTR1"}).json()["order"]
    assert ob.post(url + "/confirm", json={"amount": 2_080_000, "ref": "UTR1"}).status_code == 409
    o = f"/orders/{oid}"
    v = ob.get("/dashboard/federation", params={"order_id": oid, "day": soon(0)}).json()
    assert v["order"]["status"] == "costed" and v["buyer"]["paid"] == 2_080_000

    # the sample: only after the split, changed once, then approved by the buyer
    pic = {"files": {"photo": ("s.png", PNG)}, "data": {"by_hand": "true"}}
    assert ob.post(o + "/rounds", **pic).status_code == 409
    ob.post(o + "/split", json={}).raise_for_status()
    ob.post(o + "/split/approve", json={}).raise_for_status()
    assert lead.post(o + "/groups/SIM-SHG-01/split", json={}).json()["detail"] == "the buyer has not approved the sample yet"
    assert ob.post(o + "/rounds", **pic).json() == {"round": 1}
    assert ob.post(o + "/rounds", **pic).status_code == 409
    assert web.post("/request/see-photo", json={"token": t, "round": 1}).content == PNG
    assert ob.post(o + "/groups/SIM-SHG-01/copy-sent").status_code == 409
    assert web.post("/request/sample", json={"token": t, "round": 1, "ok": False}).status_code == 409  # say what to change
    web.post("/request/sample", json={"token": t, "round": 1, "ok": False, "change": "Longer handles"}).raise_for_status()
    ob.post(o + "/rounds", **pic).raise_for_status()
    assert web.post("/request/sample", json={"token": t, "round": 1, "ok": True}).status_code == 409
    web.post("/request/sample", json={"token": t, "round": 2, "ok": True}).raise_for_status()

    # the leader: copy, question, understood, and only then her split
    g = o + "/groups/SIM-SHG-01"
    assert lead.post(g + "/copy-received").status_code == 409
    ob.post(g + "/copy-sent").raise_for_status()
    stage = lead.get("/dashboard/leader", params={"order_id": oid, "group_id": "SIM-SHG-01", "day": soon(0)}).json()["stage"]
    assert stage["stage"] == "brief" and stage["who"] == "leader"
    assert lead.post(g + "/understood").status_code == 409
    lead.post(g + "/copy-received").raise_for_status()
    lead.post(g + "/question", json={"text": "Which thread?"}).raise_for_status()
    assert lead.post(g + "/understood").status_code == 409
    ob.post(g + "/answer", json={"text": "White cotton"}).raise_for_status()
    s = lead.get(g + "/sheet").json()
    assert s["sheet"]["must"] == ["Double-stitched handles"] and "price" not in s["sheet"] and len(s["groups"]) == 1
    assert lead.get(o + "/groups/SIM-SHG-02/sheet").status_code == 403
    assert lead.post(g + "/split", json={}).status_code == 409
    lead.post(g + "/understood").raise_for_status()
    lead.post(g + "/split", json={}).raise_for_status()

    # the link the buyer shares is the read-only one
    path = web.post("/request/share", json={"token": t}).json()["path"]
    token = path.split("#")[1]
    assert web.post("/track/view", json={"token": token}).json()["order"]["buyer"] == "Lotus Events"
    assert web.post("/request/view", json={"token": token}).status_code == 404
    assert ob.get("/ledger/verify").json()["intact"]
    with SessionLocal() as db:  # contact details are never in the permanent log
        log = str([e.payload for e in db.scalars(select(Event))])
    assert not any(x in log for x in ("9845012345", "Asha", "MG Road"))


def test_who_may_see_and_do_what(web):
    t = send(web)
    ob, admin = signin(OB), signin(ADMIN)
    rid = ob.get("/requests").json()["requests"][0]["id"]
    assert signin(VIEWER).get("/requests").status_code == 403
    assert signin(LEAD1).get("/requests").status_code == 403
    assert admin.post(f"/requests/{rid}/call", json={"text": "x"}).status_code == 403
    with SessionLocal.begin() as s:
        s.execute(update(BuyerRequest).values(federation_id=OTHER))
    assert ob.get("/requests").json()["requests"] == []
    for call in (lambda: ob.get(f"/requests/{rid}"), lambda: ob.post(f"/requests/{rid}/decline", json={"text": "no"}),
                 lambda: ob.post(f"/requests/{rid}/link"), lambda: offer(ob, rid)):
        assert call().status_code == 403
    assert view(web, t)["status"] == "new"


def test_the_form_refuses_what_it_should(web):
    bad = [dict(phone="12345"), dict(phone="1111111111"), dict(due=soon(3)), dict(due=soon(900)), dict(product="see www.spam.top"),
           dict(details={"Size": "http://x.co/a"}), dict(trade="magic"), dict(state="Atlantis"), dict(federation_id=OTHER),
           dict(preferred_group="SIM-SHG-05"), dict(token="short")]
    for x in bad:
        assert web.post("/request/send", json=form(**x)).status_code == 409, x
    for x in (dict(quantity=0), dict(consent=False), dict(email="nope"), dict(contact="x" * 400)):
        assert web.post("/request/send", json=form(**x)).status_code == 422, x
    # a bot is told all is well, and nothing is kept
    assert web.post("/request/send", json=form(website="http://x")).json() == {"ok": True}
    # a person who was very quick is told, not dropped
    assert "Send again" in web.post("/request/send", json=form(seconds=1)).json()["detail"]
    signin(ADMIN).post("/requests-form", json={"on": False}).raise_for_status()
    assert web.post("/request/send", json=form()).status_code == 409
    left = signin(OB).get("/requests").json()
    assert left["open"] is False and left["requests"] == []
    assert signin(OB).post("/requests-form", json={"on": True}).status_code == 403


def test_a_double_click_makes_one_request(web):
    f = form()
    with ThreadPoolExecutor(4) as pool:
        assert {r.status_code for r in pool.map(lambda _: TestClient(app).post("/request/send", json=f), range(4))} == {200}
    assert len(signin(OB).get("/requests").json()["requests"]) == 1
    assert "already sent" in web.post("/request/send", json=form()).json()["detail"]


def test_limits_per_phone_federation_and_connection(web, monkeypatch):
    ob = signin(OB)
    send(web)
    send(web, quantity=50)
    assert "already have requests open" in web.post("/request/send", json=form(quantity=60)).json()["detail"]
    rid = ob.get("/requests").json()["requests"][0]["id"]
    ob.post(f"/requests/{rid}/spam").raise_for_status()
    assert web.post("/request/send", json=form(quantity=60)).json()["detail"] == requests.TOO_MANY  # and it isn't told why
    # past the federation's limit, the admin gets it and passes it on
    monkeypatch.setattr(requests, "PER_FEDERATION", 1)
    t = send(web, phone="9845099999")
    assert view(web, t)["federation"] is None
    admin = signin(ADMIN)
    mine = next(r for r in admin.get("/requests").json()["requests"] if r["federation_id"] is None)
    assert ob.post(f"/requests/{mine['id']}/assign", json={"federation_id": FED}).status_code == 403
    admin.post(f"/requests/{mine['id']}/assign", json={"federation_id": FED}).raise_for_status()
    assert view(web, t)["federation"]["name"]
    # one connection, and only when the proxy passes on a real address
    far = TestClient(app, client=("49.36.10.9", 1))
    codes = [far.post("/request/send", json=form(phone="1")).status_code for _ in range(11)]
    assert codes == [409] * 10 + [429]
    assert TestClient(app, client=("172.18.0.1", 1)).post("/request/send", json=form(phone="1")).status_code == 409


def test_only_one_of_two_office_bearers_confirms(web):
    a, b = signin(OB), signin(OB)
    t, rid = agreed(web, a)
    with ThreadPoolExecutor(2) as pool:
        codes = list(pool.map(lambda c: c.post(f"/requests/{rid}/confirm", json={"amount": 2_080_000, "ref": "U"}).status_code, (a, b)))
    assert sorted(codes) == [200, 409]
    with SessionLocal() as s:
        assert len(s.scalars(select(Order)).all()) == 1
    assert web.post("/request/cancel", json={"token": t}).status_code == 409  # too late once it is an order


def test_new_terms_need_a_new_yes_and_offers_lapse(web):
    ob = signin(OB)
    t, rid = agreed(web, ob)
    offer(ob, rid, price=5500).raise_for_status()
    assert ob.post(f"/requests/{rid}/confirm", json={"amount": 9_999_999, "ref": "U"}).status_code == 409
    with SessionLocal.begin() as s:
        r = s.get(BuyerRequest, rid)
        r.offers[-1].expires_at = datetime.now(IST) - timedelta(minutes=1)
    assert view(web, t)["offer"]["expired"]
    assert "expired" in web.post("/request/agree", json={"token": t, "version": 2}).json()["detail"]
    ob.post(f"/requests/{rid}/decline", json={"text": "No capacity this month"}).raise_for_status()
    v = view(web, t)
    assert v["status"] == "declined" and v["reason"] == "No capacity this month"
    assert offer(ob, rid).status_code == 409


def test_a_lost_page_is_replaced(web):
    ob, t = signin(OB), send(web)
    rid = ob.get("/requests").json()["requests"][0]["id"]
    new = ob.post(f"/requests/{rid}/link").json()["path"].split("#")[1]
    assert web.post("/request/view", json={"token": t}).status_code == 404
    assert view(web, new)["id"] == rid


def test_contact_details_go_after_a_while(web):
    ob, t = signin(OB), send(web)
    keep = send(web, phone="9845099999")
    rid = view(web, t)["id"]
    ob.post(f"/requests/{rid}/decline", json={"text": "Sorry"}).raise_for_status()
    with SessionLocal.begin() as s:
        s.execute(update(BuyerRequest).where(BuyerRequest.id == rid).values(updated_at=datetime.now(IST) - timedelta(days=91)))
    r = {x["id"]: x for x in ob.get("/requests").json()["requests"]}
    assert r[rid]["phone"] is None and r[rid]["contact"] is None and r[rid]["place"] is None
    assert r[view(web, keep)["id"]]["phone"]


def test_capacity_counts_other_orders_but_not_the_wait_for_a_sample(web):
    ob = signin(OB)
    send(web)
    rid = ob.get("/requests").json()["requests"][0]["id"]
    before = ob.get(f"/requests/{rid}").json()["check"]

    def order(quantity):
        oid = ob.post("/orders", json={"federation_id": FED, "buyer": "B", "product": "cloth bag", "quantity": quantity,
                                       "price_per_piece": 4800, "material_per_piece": 1800, "due": soon(45)}).json()["id"]
        for step in (("quote", {"daily_wage": 40000}), ("split", {}), ("split/approve", {})):
            ob.post(f"/orders/{oid}/{step[0]}", json=step[1]).raise_for_status()
        return oid, ob.get(f"/requests/{rid}").json()["check"]

    a, small = order(2_000)  # fits in the days the sample takes, so nothing is lost
    assert small["total"] == before["total"]
    b, large = order(14_000)
    assert 0 < large["total"] < before["total"]
    assert [a, b] in [g["orders"] for g in large["groups"]]


def test_the_admin_adds_and_lists_a_federation(web):
    admin = signin(ADMIN)
    new = {"id": "clf-9", "name": "Tumakuru CLF", "state": "Karnataka", "district": "Tumkur", "serves": ["Hassan"],
           "bearer_name": "Office bearer", "bearer_phone": "9845011111", "bearer_password": "long-enough-1"}
    assert signin(OB).post("/federations", json=new).status_code == 403
    assert admin.post("/federations", json=new | {"bearer_phone": OB}).status_code == 409  # and no half-made federation
    r = admin.post("/federations", json=new)
    assert r.status_code == 200, r.text
    assert r.json()["listed"] is False
    assert admin.post("/federations", json=new | {"bearer_phone": "9845022222"}).status_code == 409
    with SessionLocal.begin() as s:
        g = s.get(Group, "SIM-SHG-01")
        g.federation_id = "CLF-9"
    where = {"state": "Karnataka", "district": "Tumakuru", "trade": "tailoring"}
    assert "CLF-9" not in [f["id"] for f in web.post("/request/find", json=where).json()]
    body = {"listed": True, "state": "Karnataka", "district": "Tumkur", "serves": ["Hassan"]}
    admin.post("/federations/CLF-9/listing", json=body).raise_for_status()
    found = web.post("/request/find", json=where).json()
    assert [(f["id"], f["near"]) for f in found] == [("CLF-9", 0), (FED, 2)]
    bearer = signin("9845011111", "long-enough-1")
    assert bearer.post("/federations/CLF-9/pause", json={"on": True}).status_code == 403  # password first
    ob = signin(OB)
    assert ob.post("/federations/CLF-9/pause", json={"on": True}).status_code == 403
    ob.post(f"/federations/{FED}/pause", json={"on": True}).raise_for_status()
    assert [f["id"] for f in web.post("/request/find", json=where).json()] == ["CLF-9"]
    assert date.fromisoformat(web.get("/request/form").json()["today"]) == TODAY


def test_an_order_without_a_deposit_can_still_be_confirmed(web):
    ob = signin(OB)
    t, rid = agreed(web, ob)
    offer(ob, rid, deposit_bp=0).raise_for_status()  # new terms, so a new yes
    web.post("/request/agree", json={"token": t, "version": 2}).raise_for_status()
    assert view(web, t)["offer"]["sheet"]["deposit"] == 0
    oid = ob.post(f"/requests/{rid}/confirm", json={"amount": 0}).json()["order"]
    assert ob.get("/dashboard/federation", params={"order_id": oid, "day": soon(0)}).json()["buyer"]["paid"] == 0


def test_an_agreed_request_nobody_paid_for_is_cleared_too(web):
    ob = signin(OB)
    t, rid = agreed(web, ob)
    assert ob.post(f"/requests/{rid}/confirm", json={"amount": 0}).status_code == 409  # a deposit was agreed
    with SessionLocal.begin() as s:
        s.execute(update(BuyerRequest).where(BuyerRequest.id == rid).values(updated_at=datetime.now(IST) - timedelta(days=91)))
    row = next(r for r in ob.get("/requests").json()["requests"] if r["id"] == rid)
    assert (row["phone"], row["contact"], row["status"]) == (None, None, "cancelled")


def test_a_photo_is_saved_only_inside_the_upload_folder(tmp_path, monkeypatch):
    from fastapi import HTTPException, UploadFile

    from paaludar.api.uploads import save_upload
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))

    def photo(name):
        return UploadFile(io.BytesIO(PNG), filename=name)
    saved = save_upload("7", photo("../../etc/Mine.PNG"))
    assert saved.startswith(str(tmp_path / "7") + "/") and saved.endswith(".png") and "Mine" not in saved
    for folder in ("..", "../elsewhere", "/etc"):
        with pytest.raises(HTTPException) as e:
            save_upload(folder, photo("a.png"))
        assert e.value.status_code == 400
    with pytest.raises(HTTPException) as e:
        save_upload("7", photo("a.png.sh"))
    assert e.value.status_code == 415
    assert [x.name for x in tmp_path.iterdir()] == ["7"]


def test_a_district_is_matched_with_or_without_the_word():
    for typed in ("Mandya", " mandya  District", "MANDYA dist.", "mandya dist"):
        assert requests.place(typed) == "mandya"
    assert requests.place("District") == "district" and requests.place(None) == ""
