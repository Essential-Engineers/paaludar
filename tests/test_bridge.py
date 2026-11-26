"""The Exotel stream bridge, driven by a fake Exotel over the websocket. No real call, no credits."""

import array
import base64
import math
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from paaludar import speech
from paaludar.api.main import app
from paaludar.calls import start_call
from paaludar.core.money import rupees
from paaludar.db import SessionLocal, settings
from paaludar.models import CheckIn, Payout, PayoutLine, PayoutStatus
from paaludar.seed import seed
from paaludar.telephony import audio, exotel, service

DAY = date(2026, 11, 26)
MEMBER = "SIM-SHG-01-M02"
TEST_PHONE = "09999900000"


@pytest.fixture(scope="module")
def order_id():
    seed()
    c = TestClient(app)
    oid = c.post("/orders", json={
        "federation_id": "SIM-CLF-01", "buyer": "Simulated Buyer", "product": "cloth bag", "quantity": 10_000,
        "price_per_piece": rupees(48), "material_per_piece": rupees(18), "due": "2026-12-15",
    }).json()["id"]
    c.post(f"/orders/{oid}/quote", json={"daily_wage": rupees(400)})
    c.post(f"/orders/{oid}/split", json={"today": "2026-11-25"})
    c.post(f"/orders/{oid}/split/approve", json={"approver": "fed"})
    c.post(f"/orders/{oid}/groups/SIM-SHG-01/split", json={"leader": "SIM-SHG-01-M01", "today": "2026-11-25"})
    for a in c.get(f"/orders/{oid}").json()["assignments"]:
        c.post(f"/assignments/{a['id']}/respond", json={"accept": a["proposed"]})
    return oid


@pytest.fixture(autouse=True)
def no_stream_token(monkeypatch):
    monkeypatch.setattr(settings, "exotel_stream_token", "")


@pytest.fixture
def fake_speech(monkeypatch):
    said, replies = [], []
    wav = audio.pcm_to_wav(b"\x00\x00" * 2400)
    monkeypatch.setattr(speech, "speak_parts", lambda text, lang, prepared=None: (said.append(text), iter([wav]))[1])
    monkeypatch.setattr(speech, "hear", lambda wav, lang: replies.pop(0))
    return said, replies


def _new_call(order_id, sid):
    with SessionLocal() as s:
        call, _ = start_call(s, "checkin", MEMBER, order_id, DAY)
        call.dialled, call.provider_sid = TEST_PHONE, sid
        s.commit()
        return call.id


def _until_mark(ws) -> tuple[int, str]:
    n = 0
    while True:
        msg = ws.receive_json()
        if msg["event"] == "media":
            assert len(base64.b64decode(msg["media"]["payload"])) % audio.FRAME_BYTES == 0
            n += 1
        elif msg["event"] == "mark":
            return n, msg["mark"]["name"]


def _played(ws):
    _, name = _until_mark(ws)
    ws.send_json({"event": "mark", "stream_sid": "S1", "mark": {"name": name}})


def _start(ws, sid):
    ws.send_json({"event": "connected"})
    ws.send_json({"event": "start", "stream_sid": "S1", "start": {
        "stream_sid": "S1", "call_sid": sid, "from": TEST_PHONE, "to": "08047291991",
        "media_format": {"encoding": "audio/x-raw", "sample_rate": 8000}}})


def _made(order_id) -> int | None:
    with SessionLocal() as s:
        row = s.scalars(select(CheckIn).where(CheckIn.order_id == order_id, CheckIn.member_id == MEMBER,
                                              CheckIn.day == DAY)).first()
        return None if row is None else row.made


def test_keypad_checkin_over_stream(order_id, fake_speech):
    said, _ = fake_speech
    _new_call(order_id, "CA-KEYPAD")
    with TestClient(app).websocket_connect("/exotel/stream") as ws:
        _start(ws, "CA-KEYPAD")
        _played(ws)  # greeting
        for key in "18#":
            ws.send_json({"event": "dtmf", "stream_sid": "S1", "dtmf": {"digit": key, "duration": "120"}})
        _played(ws)  # "you said 18"
        assert "18" in said[-1]
        ws.send_json({"event": "dtmf", "stream_sid": "S1", "dtmf": {"digit": "1"}})
        _played(ws)  # saved
    assert _made(order_id) == 18


def _tone(seconds: float, amplitude: int) -> bytes:
    n = int(seconds * audio.RATE)
    return array.array("h", (int(amplitude * math.sin(2 * math.pi * 300 * i / audio.RATE)) for i in range(n))).tobytes()


def _speak_into(ws, pcm: bytes):
    for i in range(0, len(pcm), 3200):
        ws.send_json({"event": "media", "stream_sid": "S1",
                      "media": {"chunk": i // 3200, "payload": base64.b64encode(pcm[i:i + 3200]).decode()}})


def test_spoken_checkin_over_stream(order_id, fake_speech):
    said, replies = fake_speech
    replies += ["ಇವತ್ತು ಇಪ್ಪತ್ತು ಮಾಡಿದೆ", "ಹೌದು"]
    _new_call(order_id, "CA-VOICE")
    with TestClient(app).websocket_connect("/exotel/stream") as ws:
        _start(ws, "CA-VOICE")
        _played(ws)
        _speak_into(ws, _tone(0.3, 0) + _tone(0.8, 4000) + _tone(1.0, 0))  # quiet, speech, quiet
        _played(ws)
        assert "20" in said[-1]
        _speak_into(ws, _tone(0.5, 4000) + _tone(1.0, 0))
        _played(ws)
    assert _made(order_id) == 20 and not replies


def test_filler_is_ignored_and_call_audio_is_deleted(order_id, fake_speech, tmp_path, monkeypatch):
    said, replies = fake_speech
    replies += ["ಹ್ಞೂ.", "ಇಪ್ಪತ್ತೊಂದು", "ಹೌದು"]
    monkeypatch.setattr(settings, "call_audio_dir", str(tmp_path))
    call_id = _new_call(order_id, "CA-FILLER")
    folder = service.call_dir(call_id)
    folder.mkdir(parents=True)
    (folder / "greeting.wav").write_bytes(audio.pcm_to_wav(b"\x00\x00" * 4000))
    with TestClient(app).websocket_connect("/exotel/stream") as ws:
        _start(ws, "CA-FILLER")
        _played(ws)
        _speak_into(ws, _tone(0.5, 4000) + _tone(1.0, 0))  # "hmm": nothing is said back
        _speak_into(ws, _tone(0.8, 4000) + _tone(1.0, 0))
        _played(ws)
        assert said[1:] == ["ಸರಿ, 21. ಹೌದಾ?"]  # nothing said back to the "hmm"
        _speak_into(ws, _tone(0.5, 4000) + _tone(1.0, 0))
        _played(ws)
    assert _made(order_id) == 21 and not replies
    assert not folder.exists()  # her name and numbers are not kept after the call


def test_pin_is_keypad_only_and_never_logged(order_id, fake_speech, caplog, monkeypatch):
    said, replies = fake_speech
    replies += ["हाँ"]
    heard = []
    monkeypatch.setattr(speech, "hear", lambda wav, lang: (heard.append(1), replies.pop(0))[1])
    with SessionLocal() as s:
        p = Payout(order_id=order_id, group_id="SIM-SHG-01", received=0, material=0, overhead=0, fund_bp=0,
                   group_fund=0, labour_pool=249_600, status=PayoutStatus.VOTING, prepared_by="SIM-SHG-01-M01")
        p.lines = [PayoutLine(member_id=MEMBER, made=212, accepted=208, share=249_600)]
        s.add(p)
        s.flush()
        call, _ = start_call(s, "statement", MEMBER, order_id, DAY, p.lines[0].id)
        call.dialled, call.provider_sid = TEST_PHONE, "CA-PIN"
        s.commit()
    caplog.set_level("INFO", logger="paaludar.bridge")
    with TestClient(app).websocket_connect("/exotel/stream") as ws:
        _start(ws, "CA-PIN")
        _played(ws)
        _speak_into(ws, _tone(0.5, 4000) + _tone(1.0, 0))  # saying it aloud: never sent to the recogniser
        for key in "1234":  # no # needed: four digits submit
            ws.send_json({"event": "dtmf", "stream_sid": "S1", "dtmf": {"digit": key}})
        _played(ws)
        assert "2496" in said[-1] and heard == []
        _speak_into(ws, _tone(0.5, 4000) + _tone(1.0, 0))
        _played(ws)
    assert heard == [1] and "1234" not in caplog.text and "'1'" not in caplog.text


def test_barge_in_clears_queued_audio(order_id, fake_speech):
    _new_call(order_id, "CA-BARGE")
    with TestClient(app).websocket_connect("/exotel/stream") as ws:
        _start(ws, "CA-BARGE")
        _until_mark(ws)  # greeting queued, not yet played
        ws.send_json({"event": "dtmf", "stream_sid": "S1", "dtmf": {"digit": "*"}})
        assert ws.receive_json()["event"] == "clear"
        _played(ws)  # absence prompt follows straight away
        ws.send_json({"event": "stop", "stream_sid": "S1", "stop": {"reason": "callended"}})


def test_token_in_custom_parameters(order_id, fake_speech, monkeypatch):
    monkeypatch.setattr(settings, "exotel_stream_token", "secret")
    _new_call(order_id, "CA-TOKEN")
    client = TestClient(app)
    with client.websocket_connect("/exotel/stream") as ws:  # no ?token on the URL
        ws.send_json({"event": "start", "stream_sid": "S1", "start": {
            "stream_sid": "S1", "call_sid": "CA-TOKEN", "from": TEST_PHONE, "custom_parameters": {"token": "secret"}}})
        _played(ws)
    with client.websocket_connect("/exotel/stream") as ws:
        ws.send_json({"event": "start", "stream_sid": "S2", "start": {
            "stream_sid": "S2", "call_sid": "CA-TOKEN", "custom_parameters": {"token": "wrong"}}})
        with pytest.raises(Exception):
            ws.receive_json()  # closed without playing anything


def test_only_allowlisted_numbers_are_dialled(monkeypatch):
    monkeypatch.setattr(settings, "exotel_allowed_numbers", "+91 99999 00000")
    assert exotel.allowed("09999900000") and not exotel.allowed("+919000000002")
    with pytest.raises(exotel.TelephonyError):
        exotel.dial("+919000000002")
