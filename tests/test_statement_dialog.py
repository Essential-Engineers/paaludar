import pytest

from paaludar.core import pin
from paaludar.ivr import dialog
from paaludar.ivr.scripts import money


def _call(lang="hi", made=212, paid=208, share=249_600):
    call = dialog.new_call("statement", lang, {"name": "Leela", "product": "x", "made": made, "paid": paid, "share": share})
    return call, dialog.step(call)


def test_pin_hash_round_trip():
    h = pin.hash_pin("4821")
    assert pin.check("4821", h) and not pin.check("4822", h) and "4821" not in h
    assert not pin.check("4821", None)
    with pytest.raises(ValueError):
        pin.hash_pin("12345")


def test_money_is_said_as_rupees_and_paise():
    assert money("hi", 887_025) == "8870 रुपये 25 पैसे" and money("en", 50_000) == "500 rupees"


def test_statement_after_pin_then_approve():
    call, first = _call()
    assert "पिन" in first.say and "2496" not in first.say  # nothing private before the PIN
    t = dialog.step(call, digits=dialog.PIN_OK)
    assert t.effect == ("statement.heard", {}) and "2496 रुपये" in t.say and "4 के पैसे नहीं बने" in t.say
    assert dialog.step(call, speech="हाँ, सही है").effect == ("vote", {"vote": "approve"})


def test_spoken_pin_is_refused_without_penalty():
    call, _ = _call()
    t = dialog.step(call, speech="एक दो तीन चार")
    assert "मत बताइए" in t.say and call["data"]["pin_fails"] == 0 and call["state"] == "pin"


def test_three_wrong_pins_end_the_call():
    call, _ = _call("en")
    for _ in range(2):
        t = dialog.step(call, digits=dialog.PIN_BAD)
        assert t.effect == ("pin.failed", {}) and not t.done
    t = dialog.step(call, digits=dialog.PIN_BAD)
    assert t.done and "leader" in t.say and t.effect == ("pin.failed", {})


def test_repeat_then_dispute():
    call, _ = _call("kn", made=200, paid=200)
    dialog.step(call, digits=dialog.PIN_OK)
    t = dialog.step(call, speech="ಮತ್ತೊಮ್ಮೆ ಹೇಳಿ")
    assert "2496 ರೂಪಾಯಿ" in t.say and t.effect is None and "ಹಣ ಇಲ್ಲ" not in t.say
    assert dialog.step(call, digits="3").effect is None  # keypad repeat
    assert dialog.step(call, speech="ಇಲ್ಲ").effect == ("vote", {"vote": "dispute"})
