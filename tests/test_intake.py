"""Order intake with a fake Lyzr agent: what the model says is only a draft, and a number it changed
or a quote it made up is flagged, never passed on."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from paaludar import intake, lyzr
from paaludar.api import public
from paaludar.api.main import app
from paaludar.db import SessionLocal, settings
from paaludar.models import Event, Order
from paaludar.seed import seed

TODAY = date(2026, 11, 27)
FED = "SIM-CLF-01"
PO = """PURCHASE ORDER No. GT/PO/2611
From: GreenThread Retail Pvt Ltd, Bengaluru
To: Mandya Cluster Level Federation
Item: Cotton cloth shopping bag, natural colour, 14 x 16 inch
Qty: 4,000 pcs
Rate: Rs. 48/- per piece
Delivery: on or before 15th December 2026"""


def f(value, quote):
    return {"value": value, "quote": quote}


def answer(**over):
    base = {"buyer": f("GreenThread Retail Pvt Ltd", "GreenThread Retail Pvt Ltd"),
            "product": f("Cotton cloth shopping bag", "Cotton cloth shopping bag"),
            "quantity": f(4000, "Qty: 4,000 pcs"), "price_per_piece_rupees": f("48", "Rate: Rs. 48/- per piece"),
            "material_per_piece_rupees": f(None, None), "overhead_total_rupees": f(None, None),
            "due": f("2026-12-15", "on or before 15th December 2026"),
            "spec": [{"name": "size", "value": "14 x 16 inch", "quote": "14 x 16 inch"},
                     {"name": "handles", "value": "rope", "quote": "rope handles"}],
            "notes": ""}
    return base | over


class Fake:
    def __init__(self, out, copied=None):
        self.out, self.copied, self.asked, self.uploaded = out, copied, [], []

    def upload_image(self, path):
        self.uploaded.append(path)
        return f"asset-{len(self.uploaded)}"

    def ask(self, agent_id, message, assets=None):
        self.asked.append(message)
        return self.copied if agent_id == "reader" else self.out


@pytest.fixture(scope="module", autouse=True)
def db():
    seed()


@pytest.fixture(autouse=True)
def agent_id(monkeypatch):
    monkeypatch.setattr(settings, "lyzr_intake_agent_id", "test-agent")
    monkeypatch.setattr(settings, "lyzr_reader_agent_id", "reader")


def read(out, text=PO):
    with SessionLocal() as s:
        r = intake.read_order(s, FED, text, "text", TODAY, agent=Fake(out))
        s.commit()
        return r


def test_a_clean_order_becomes_a_draft_in_paise_and_nothing_more():
    with SessionLocal() as s:
        orders = s.scalar(select(func.count()).select_from(Order))
    r = read(answer())
    d = r["draft"]
    assert d["quantity"] == 4000 and d["price_per_piece"] == 4800 and d["due"] == "2026-12-15"
    assert d["buyer"] == "GreenThread Retail Pvt Ltd" and d["overhead_total"] == 0
    assert d["spec"] == {"size": "14 x 16 inch"}  # "rope handles" is not in the order
    assert r["to_check"] == ["material_per_piece_rupees"] and not r["ready"]
    with SessionLocal() as s:
        assert s.scalar(select(func.count()).select_from(Order)) == orders  # she confirms; intake creates nothing
        e = s.scalars(select(Event).where(Event.kind == "intake.read").order_by(Event.seq.desc())).first()
        assert e.payload["actor"] == f"federation:{FED}" and e.payload["source"] == PO


def test_a_number_the_model_changed_is_flagged_and_left_out():
    r = read(answer(quantity=f(5000, "Qty: 4,000 pcs"), price_per_piece_rupees=f("84", "Rate: Rs. 48/- per piece")))
    assert "5000 is not the number" in r["fields"]["quantity"]["problem"] and r["draft"]["quantity"] is None
    assert "84 rupees is not the amount" in r["fields"]["price_per_piece_rupees"]["problem"] and r["draft"]["price_per_piece"] is None
    assert {"quantity", "price_per_piece_rupees"} <= set(r["to_check"])


def test_a_long_quote_with_several_numbers_is_flagged():
    line = "Qty: 4,000 pcs\nRate: Rs. 48/- per piece"
    r = read(answer(quantity=f(4000, line), price_per_piece_rupees=f("48", PO)))
    assert "several numbers" in r["fields"]["quantity"]["problem"] and r["draft"]["quantity"] is None
    assert "several numbers" in r["fields"]["price_per_piece_rupees"]["problem"]


def test_the_due_date_must_match_day_month_and_year():
    def due(value, quote, text=PO):
        return read(answer(due=f(value, quote)), text=text)["fields"]["due"]["problem"]
    assert due("2027-12-15", "on or before 15th December 2026") == "year 2027 is not in the purchase order"
    assert due("2026-12-15", "on or before 15th January 2026") == "month 12 is not in the purchase order"
    dated = PO + "\nDeliver by 05/01/2027"
    assert "day/month/year" in due("2027-05-01", "Deliver by 05/01/2027", dated)
    assert due("2027-01-05", "Deliver by 05/01/2027", dated) is None
    assert due("2026-12-20", "ಡಿಸೆಂಬರ್ 20ರ ಒಳಗೆ ಬೇಕು.", "ಡಿಸೆಂಬರ್ 20ರ ಒಳಗೆ ಬೇಕು.") is None
    assert due("2026-12-20", "20 दिसंबर तक चाहिए।", "20 दिसंबर तक चाहिए।") is None
    assert due("2026-12-20", "by the 20th", "Need it by the 20th") == "month 12 is not in the purchase order"


def test_a_quote_that_is_not_in_the_order_is_flagged():
    r = read(answer(quantity=f(4000, "Quantity 4000 bags")))
    assert "not in the purchase order" in r["fields"]["quantity"]["problem"] and not r["fields"]["quantity"]["found_in_source"]


def test_bad_amounts_dates_and_the_federation_as_buyer():
    r = read(answer(price_per_piece_rupees=f("48.505", "Rs. 48"), due=f("2026-11-02", "15th December 2026"),
                    buyer=f("Mandya Cluster Level Federation", "To: Mandya Cluster Level Federation")))
    assert "not an amount" in r["fields"]["price_per_piece_rupees"]["problem"]
    assert r["fields"]["due"]["problem"] == "the date has passed"
    assert "not the buyer" in r["fields"]["buyer"]["problem"] and r["draft"]["buyer"] is None
    r = read(answer(due=f("2026-12-16", "on or before 15th December 2026")))
    assert r["fields"]["due"]["problem"] == "day 16 is not in the purchase order"
    chamber = "From: Federation of Karnataka Chambers of Commerce\n" + PO
    r = read(answer(buyer=f("Federation of Karnataka Chambers of Commerce", "Federation of Karnataka Chambers of Commerce")),
             text=chamber)
    assert r["fields"]["buyer"]["problem"] is None


def test_a_count_spoken_in_kannada_words_is_checked_too():
    said = "ನಮಗೆ ಮೂರು ಸಾವಿರ ಹತ್ತಿ ಬಟ್ಟೆ ಚೀಲಗಳು ಬೇಕು."
    r = read(answer(quantity=f(3000, "ಮೂರು ಸಾವಿರ ಹತ್ತಿ ಬಟ್ಟೆ ಚೀಲಗಳು"), buyer=f(None, None)), text=said)
    assert r["fields"]["quantity"]["problem"] is None and r["draft"]["quantity"] == 3000
    r = read(answer(quantity=f(4000, "ಮೂರು ಸಾವಿರ ಹತ್ತಿ ಬಟ್ಟೆ ಚೀಲಗಳು")), text=said)
    assert r["draft"]["quantity"] is None


def test_routes(monkeypatch):
    fake = Fake(answer())
    monkeypatch.setattr(lyzr, "client", lambda: fake)
    c = TestClient(app)
    r = c.post("/intake/text", json={"federation_id": FED, "text": PO, "today": TODAY.isoformat()})
    assert r.status_code == 200 and r.json()["draft"]["price_per_piece"] == 4800
    assert "<<<\n" + PO + "\n>>>" in fake.asked[-1] and TODAY.isoformat() in fake.asked[-1]
    assert c.post("/intake/text", json={"federation_id": "NOPE", "text": PO}).status_code == 409
    r = c.post("/intake/voice", data={"federation_id": FED, "language": "kn"}, files={"audio": ("po.txt", b"x")})
    assert r.status_code == 415
    r = c.post("/intake/voice", data={"federation_id": "NOPE", "language": "kn"}, files={"audio": ("po.ogg", b"x")})
    assert r.status_code == 409  # refused before the voice note is sent to be transcribed

    def down(*a, **k):
        raise lyzr.LyzrError("lyzr /v3/inference/chat/: HTTP 500")
    monkeypatch.setattr(fake, "ask", down)
    assert c.post("/intake/text", json={"federation_id": FED, "text": PO}).status_code == 503
    monkeypatch.setattr(settings, "lyzr_intake_agent_id", "")
    assert "lyzr_agents.py" in c.post("/intake/text", json={"federation_id": FED, "text": PO}).json()["detail"]
    assert TestClient(public.app).post("/intake/text", json={}).status_code == 404


def test_the_real_client_is_never_called_by_tests():
    with pytest.raises(AssertionError):
        lyzr.Lyzr("k").agents()



def test_a_note_cannot_bring_in_a_number_of_its_own():
    r = read(answer(notes="Buyer may want 500 more later."))
    assert "500" not in r["notes"] and "left out" in r["notes"]
    assert read(answer(notes="Check the 15th December date."))["notes"] == "Check the 15th December date."


def test_a_photographed_order_is_copied_out_then_checked_like_text(monkeypatch, tmp_path):
    fake = Fake(answer(), copied={"text": PO, "legible": True, "reason": ""})
    monkeypatch.setattr(lyzr, "client", lambda: fake)
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    c = TestClient(app)
    r = c.post("/intake/photo", data={"federation_id": FED, "today": TODAY.isoformat()},
               files={"photo": ("po.jpg", b"jpeg bytes", "image/jpeg")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"]["kind"] == "photo" and body["draft"]["quantity"] == 4000
    assert body["notes"].startswith("The text was copied from the photo by a model")
    assert len(fake.uploaded) == 1 and str(fake.uploaded[0]).startswith(str(tmp_path))

    fake.copied = {"text": "", "legible": False, "reason": "too blurred"}
    r = c.post("/intake/photo", data={"federation_id": FED}, files={"photo": ("po.jpg", b"x", "image/jpeg")})
    assert r.status_code == 409 and "too blurred" in r.json()["detail"]
    assert c.post("/intake/photo", data={"federation_id": FED}, files={"photo": ("po.pdf", b"x")}).status_code == 415
    monkeypatch.setattr(settings, "lyzr_reader_agent_id", "")
    assert c.post("/intake/photo", data={"federation_id": FED}, files={"photo": ("po.jpg", b"x")}).status_code == 503
