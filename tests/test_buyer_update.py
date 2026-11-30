"""Buyer progress updates (AG-07) and the number check on them (AG-08): the model writes placeholders,
code fills in the logged numbers, and any draft that states a number itself is dropped for the template."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from paaludar import buyer_update as bu
from paaludar import lyzr
from paaludar.api.main import app
from paaludar.core import guard
from paaludar.core.money import rupees
from paaludar.db import SessionLocal, settings
from paaludar.models import Event
from paaludar.seed import seed

DAY = date(2026, 11, 25)
G = "SIM-SHG-01"
FACTS = {"buyer": "Green Earth Retail", "product": "A4 folder", "as_of": DAY, "quantity": 10_000, "made": 1_480,
         "due": date(2026, 12, 15)}


class Fake:
    def __init__(self, out):
        self.out, self.asks = out, []

    def ask(self, agent_id, message, assets=None):
        self.asks.append(message)
        if isinstance(self.out, Exception):
            raise self.out
        return {"message": self.out}


@pytest.mark.parametrize("extra", [{}, {"delivered": 2_000, "accepted": 1_950}, {"short": 640},
                                   {"made": 0}, {"delivered": 500, "accepted": 0, "short": 12}])
def test_the_template_passes_its_own_check(extra):
    f = FACTS | extra
    text, why = bu.fill(bu.template(f), f, "en")
    assert why is None and "10,000" in text and "15 December 2026" in text
    assert ("640" in text) == ("short" in extra and extra["short"] == 640)


def test_the_quantity_may_be_left_out_but_not_changed():
    assert bu.fill("{made} made as of {as_of}; due {due}.", FACTS, "en")[1] is None


def test_placeholders_are_filled_in_the_buyer_s_language():
    f = FACTS | {"short": 640}
    text, why = bu.fill("{as_of} ರವರೆಗೆ {quantity} ರಲ್ಲಿ {made}ರಷ್ಟು ತಯಾರಾಗಿವೆ. {short} ತಡವಾಗಬಹುದು, ಕೊನೆಯ ದಿನ {due}.", f, "kn")
    assert why is None and "1,480ರಷ್ಟು" in text and "15 ಡಿಸೆಂಬರ್ 2026" in text
    text, why = bu.fill("{made} of {quantity} made as of {as_of}; due {due}. {product} for {buyer}.", FACTS, "hi")
    assert why is None and "25 नवंबर 2026" in text and "A4 folder" in text  # the 4 in A4 is allowed


@pytest.mark.parametrize("draft,why", [
    ("{made} of {quantity} made as of {as_of}; 9,000 left by {due}.", "numbers itself"),
    ("{made} of {quantity} made as of {as_of}, about half; due {due}.", "in words"),
    ("{made} of {quantity} made as of {as_of}; तीन हफ्ते में {due}.", "in words"),
    ("{made} of {quantity} made as of {as_of}; {left} left by {due}.", "wasn't given"),
    ("{quantity} ordered as of {as_of}; due {due}.", "left out ['made']"),
    ("{made} made as of {as_of}; due {due}. 10,000 ordered.", "numbers itself"),
    ("{made} made as of {as_of}; we will finish in early January, before {due}.", "a date itself"),
    ("{as_of} तक {made} बने; दिसंबर के अंत तक {due}.", "a date itself"),
    ("{made} of {quantity} made as of {as_of}; due {due.", "malformed"),
    ("{made} of {quantity} <<<A4 folder>>> made as of {as_of}; due {due}.", "name marks"),
])
def test_a_draft_that_states_a_number_itself_is_dropped(draft, why):
    assert why in bu.fill(draft, FACTS, "en")[1]


def test_a_swap_cannot_happen_because_the_model_never_sees_a_number():
    fake = Fake("{accepted} of {delivered} accepted.")
    f = FACTS | {"delivered": 2_000, "accepted": 1_950}
    bu._ask(f, "en", fake)
    assert not guard.numbers_in(fake.asks[0].replace("A4", ""))  # only the product name has a digit


def test_check_allows_numbers_in_names_but_requires_every_fact():
    assert guard.check("A4 folder: 10 made", ["10"], allowed=["A4 folder"]) == (True, "ok")
    assert not guard.check("A4 folder", ["10"], allowed=["A4 folder"])[0]
    assert not guard.check("10 made, 5 more", ["10"])[0]


@pytest.fixture(scope="module")
def c():
    seed()
    client = TestClient(app)
    oid = client.post("/orders", json={
        "federation_id": "SIM-CLF-01", "buyer": "Simulated Buyer", "product": "cloth bag", "quantity": 4_000,
        "price_per_piece": rupees(48), "material_per_piece": rupees(18), "due": "2026-12-15",
    }).json()["id"]
    client.oid = oid
    return client


def _start(c):
    c.post(f"/orders/{c.oid}/quote", json={"daily_wage": rupees(400)})
    c.post(f"/orders/{c.oid}/split", json={"today": DAY.isoformat()})
    c.post(f"/orders/{c.oid}/split/approve", json={"approver": "SIM-CLF-01:office-bearer"})
    for g in (x["group"] for x in c.get(f"/orders/{c.oid}").json()["shares"] if x["proposed"]):
        c.post(f"/orders/{c.oid}/groups/{g}/split", json={"leader": f"{g}-M01", "today": DAY.isoformat()})
    for a in c.get(f"/orders/{c.oid}").json()["assignments"]:
        c.post(f"/assignments/{a['id']}/respond", json={"accept": a["proposed"]})
    for i in (2, 3):
        c.post(f"/orders/{c.oid}/checkins", json={"member_id": f"{G}-M{i:02d}", "day": DAY.isoformat(), "made": 20,
                                                  "channel": "leader"})


def _update(c, **kw):
    return c.post(f"/orders/{c.oid}/buyer-update", json={"day": DAY.isoformat()} | kw)


def test_no_update_before_production_starts(c):
    r = _update(c)
    assert r.status_code == 409 and "hasn't started" in r.json()["detail"]


def test_without_a_writer_the_template_goes_out_and_is_logged(c):
    _start(c)
    r = _update(c, language="kn")
    assert r.status_code == 200, r.text
    u = r.json()
    assert u["writer"] == "template" and u["language"] == "en" and u["facts"]["made"] == "40"
    assert "40 pieces are made" in u["message"] and "4,000 pieces of cloth bag" in u["message"]
    assert any("No one has reported" in n for n in u["notes"])  # only one group has counts
    assert _update(c, language="fr").status_code == 422
    with SessionLocal() as s:
        e = s.scalars(select(Event).where(Event.kind == "buyer_update.drafted").order_by(Event.seq.desc())).first()
        assert e.payload["message"] == u["message"] and e.payload["asked_language"] == "kn"


def test_a_good_draft_is_used_and_a_bad_one_falls_back(c, monkeypatch):
    monkeypatch.setattr(settings, "lyzr_update_agent_id", "u")
    monkeypatch.setattr(settings, "lyzr_api_key", "k")
    with SessionLocal() as s:
        from paaludar.models import Order
        o = s.get(Order, c.oid)
        good = bu.draft(s, o, DAY, "en", Fake("As of {as_of}, {made} of {quantity} are made; we expect to deliver by {due}."
                                              if "short" not in bu.facts(s, o, DAY) else
                                              "As of {as_of}, {made} of {quantity} are made; {short} may miss {due}."))
        assert good["writer"] == "lyzr:gpt-4o-mini" and "As of 25 November 2026, 40 of 4,000" in good["message"]
        bad = bu.draft(s, o, DAY, "hi", Fake("{made} of {quantity}, 3 groups working, due {due} ({as_of})."))
        assert bad["writer"] == "template" and bad["language"] == "en" and "numbers itself" in bad["notes"][-1]
        down = bu.draft(s, o, DAY, "en", Fake(lyzr.LyzrError("lyzr: HTTP 500")))
        assert down["writer"] == "template" and "could not be reached" in down["notes"][-1]
        kn = Fake("{made}")
        assert bu.draft(s, o, DAY, "kn", kn)["language"] == "en" and kn.asks == []  # Kannada is never machine-written
        s.rollback()
