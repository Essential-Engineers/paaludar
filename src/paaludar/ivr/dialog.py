"""Phone call flows as small state machines. Pure: no database, no telephony.

A call is a JSON-serialisable dict, so it can be stored between webhook hits.
Each input is keypad digits ("18#", "*", "1") or an ASR transcript. Every number
is read back before it is saved. A finished step returns an effect for the
service layer to apply.
"""

from dataclasses import dataclass

from . import numbers
from .scripts import ABSENCE_REASONS, say

MAX_TRIES = 2
MAX_ABSENT_DAYS = 30


@dataclass
class Turn:
    say: str
    done: bool = False
    effect: tuple[str, dict] | None = None


def new_call(flow: str, lang: str, ctx: dict) -> dict:
    return {"flow": flow, "lang": lang, "ctx": ctx, "state": "start", "data": {}, "tries": 0}


# Spoken answers to "press 1 / press 2" questions. 1 is always yes/correct, 2 no/again.
YES = {"ಹೌದು", "ಹೂಂ", "ಸರಿ", "ಒಪ್ಪಿಗೆ", "हाँ", "हां", "जी", "सही", "ठीक", "yes", "correct", "ok"}
NO = {"ಇಲ್ಲ", "ಬೇಡ", "ತಪ್ಪು", "नहीं", "ना", "गलत", "no", "wrong"}


def parse_number(digits: str | None, speech: str | None) -> int | None:
    if digits is not None:
        d = digits.rstrip("#")
        return int(d) if d.isdecimal() else None
    return numbers.parse(speech) if speech else None


def _key(digits: str | None, speech: str | None) -> str | None:
    if digits:
        return digits.rstrip("#")[:1]
    if not speech:
        return None
    words = set(numbers._TOKEN.findall(speech.lower()))
    if words & YES and not words & NO:
        return "1"
    if words & NO and not words & YES:
        return "2"
    n = numbers.parse(speech)
    return str(n) if n is not None and n < 10 else None


def _ask(call: dict, state: str, key: str, retry: str | None = None, **values) -> Turn:
    """Say key now; on bad input, repeat `retry` (a shorter prompt) or key."""
    call["state"] = state
    call["tries"] = 0
    call["data"]["prompt"] = [retry or key, values]
    return Turn(say(call["lang"], key, **values))


def _retry(call: dict) -> Turn:
    call["tries"] += 1
    if call["tries"] > MAX_TRIES:
        call["state"] = "done"
        return Turn(say(call["lang"], "goodbye_retry"), done=True)
    key, values = call["data"]["prompt"]
    return Turn(say(call["lang"], "bad_input") + " " + say(call["lang"], key, **values))


def _finish(call: dict, key: str, effect: tuple[str, dict] | None, **values) -> Turn:
    call["state"] = "done"
    return Turn(say(call["lang"], key, **values), done=True, effect=effect)


def step(call: dict, digits: str | None = None, speech: str | None = None) -> Turn:
    """Advance a call by one input. The first call to step (with no input) gives the greeting."""
    if call["state"] == "done":
        raise ValueError("call has ended")
    return {"checkin": _checkin, "accept": _accept, "offer": _offer}[call["flow"]](call, digits, speech)


def _checkin(call, digits, speech) -> Turn:
    c, st = call["ctx"], call["state"]
    if st == "start":
        return _ask(call, "count", "checkin_ask", retry="checkin_reask", name=c["name"], product=c["product"])
    if st == "count":
        if digits and digits.startswith("*"):
            return _ask(call, "absent_days", "absent_days")
        n = parse_number(digits, speech)
        if n is None or n > c["max_per_day"]:
            return _retry(call)
        call["data"]["n"] = n
        return _ask(call, "confirm", "readback", n=n)
    if st == "confirm":
        k = _key(digits, speech)
        if k == "1":
            n = call["data"]["n"]
            return _finish(call, "checkin_saved", ("checkin.count", {"made": n}),
                           total=c["made_before"] + n, committed=c["committed"])
        if k == "2":
            return _ask(call, "count", "checkin_reask")
        return _retry(call)
    if st == "absent_days":
        n = parse_number(digits, speech)
        if n is None or not 1 <= n <= MAX_ABSENT_DAYS:
            return _retry(call)
        call["data"]["days"] = n
        return _ask(call, "absent_reason", "absent_reason")
    if st == "absent_reason":
        reason = ABSENCE_REASONS.get(_key(digits, speech) or "")
        if reason is None:
            return _retry(call)
        days = call["data"]["days"]
        return _finish(call, "absent_saved", ("checkin.absent", {"days": days, "reason": reason}), days=days)
    raise ValueError(f"bad state {st}")


def _accept(call, digits, speech) -> Turn:
    c, st = call["ctx"], call["state"]
    if st == "start":
        return _ask(call, "choice", "accept_ask", name=c["name"], product=c["product"],
                    n=c["n"], day=c["day"], month=c["month"])
    if st == "choice":
        k = _key(digits, speech)
        if k == "1":
            return _finish(call, "accept_saved", ("accept", {"accept": c["n"]}), n=c["n"])
        if k == "2":
            return _ask(call, "fewer", "fewer_ask")
        return _retry(call)
    if st == "fewer":
        n = parse_number(digits, speech)
        if n is None or n >= c["n"]:
            return _retry(call)
        call["data"]["n"] = n
        return _ask(call, "confirm", "readback", n=n)
    if st == "confirm":
        k = _key(digits, speech)
        if k == "1":
            n = call["data"]["n"]
            return _finish(call, "accept_saved", ("accept", {"accept": n}), n=n)
        if k == "2":
            return _ask(call, "fewer", "fewer_ask")
        return _retry(call)
    raise ValueError(f"bad state {st}")


def _offer(call, digits, speech) -> Turn:
    c, st = call["ctx"], call["state"]
    if st == "start":
        return _ask(call, "choice", "offer_ask", giver=c["giver"], n=c["n"], product=c["product"])
    if st == "choice":
        k = _key(digits, speech)
        if k == "1":
            return _finish(call, "offer_yes", ("transfer", {"accept": True}), n=c["n"])
        if k == "2":
            return _finish(call, "offer_no", ("transfer", {"accept": False}))
        return _retry(call)
    raise ValueError(f"bad state {st}")
