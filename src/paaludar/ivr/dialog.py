"""Phone call flows as small state machines. Pure: no database, no telephony.

A call is a JSON-serialisable dict, so it can be stored between webhook hits.
Each input is keypad digits ("18#", "*", "1") or an ASR transcript. Every number
is read back before it is saved. A finished step returns an effect for the
service layer to apply.
"""

from dataclasses import dataclass

from . import numbers
from .scripts import ABSENCE_REASONS, ABSENT_WORDS, AND, REASON_WORDS, REPEAT_WORDS, money, say

MAX_TRIES = 2
MAX_IGNORED = 2  # filler sounds ("hmm") in a row that are ignored before they count as a miss
MAX_FILLER_WORDS = 2  # longer speech that we cannot use is a miss, not a filler
MAX_ABSENT_DAYS = 30
MAX_PIN_TRIES = 3  # per call; the service layer also locks after repeated failures across calls


@dataclass
class Turn:
    say: str
    done: bool = False
    effect: tuple[str, dict] | None = None
    listen: bool = False  # nothing to say: keep listening (she made a filler sound)


def new_call(flow: str, lang: str, ctx: dict) -> dict:
    return {"flow": flow, "lang": lang, "ctx": ctx, "state": "start", "data": {}, "tries": 0}


# Spoken answers to yes/no questions. 1 is always yes/correct, 2 no/again; a negative wins
# ("सही नहीं है" is no).
YES = {"ಹೌದು", "ಹೌದಾ", "ಹೂಂ", "ಹಾ", "ಸರಿ", "ಒಪ್ಪಿಗೆ", "ಆಗುತ್ತೆ", "ಆಗುತ್ತದೆ", "ಮಾಡ್ತೀನಿ",
       "हां", "हा", "जी", "सही", "ठीक", "बिल्कुल", "yes", "correct", "ok", "okay", "right"}
NO = {"ಇಲ್ಲ", "ಬೇಡ", "ತಪ್ಪು", "ಆಗಲ್ಲ", "ಆಗೋದಿಲ್ಲ", "नहीं", "ना", "गलत", "no", "not", "wrong"}


def _words(speech: str) -> set[str]:
    return {numbers._norm(w) for w in numbers._TOKEN.findall(speech.lower())}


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
    words = _words(speech)
    if words & NO:
        return "2"
    if words & YES:
        return "1"
    n = numbers.parse(speech)
    return str(n) if n is not None and n < 10 else None


def _reason(digits: str | None, speech: str | None) -> str | None:
    if speech and not digits:
        hits = [k for k, ws in REASON_WORDS.items() if _words(speech) & ws]
        if len(hits) == 1:
            return ABSENCE_REASONS[hits[0]]
    return ABSENCE_REASONS.get(_key(digits, speech) or "")


def _confirm(call: dict, digits: str | None, speech: str | None) -> tuple[str | None, int | None]:
    """Answer to a read-back: ("1" or "2", None), or (None, n) when she says a different number
    ("नहीं, सत्रह"). Repeating the number is a yes. 1 and 2 stay keys."""
    if speech and not digits:
        n = numbers.parse(speech)
        if n is not None and n not in (1, 2):
            if n != call["data"]["n"]:
                return None, n
            return (None if _words(speech) & NO else "1"), None
    return _key(digits, speech), None


def _wants_repeat(speech: str | None) -> bool:
    return bool(speech) and bool(_words(speech) & REPEAT_WORDS)


def _wants_leave(speech: str | None) -> bool:
    return bool(speech) and numbers.parse(speech) is None and bool(_words(speech) & ABSENT_WORDS)


def _ask(call: dict, state: str, key: str, retry: str | None = None, hint: str | None = None, **values) -> Turn:
    """Say key now. After a miss, say `retry` (a shorter question) or key; after two, add the keypad `hint`."""
    call["state"] = state
    call["tries"] = call["ignored"] = 0
    call["data"]["prompt"] = [retry or key, values]
    call["data"]["hint"] = hint
    return Turn(say(call["lang"], key, **values))


def _retry(call: dict, lead: str | None = None, **lead_values) -> Turn:
    """A miss. `lead` says what went wrong when we did understand ("only 40 left")."""
    call["tries"] += 1
    lang = call["lang"]
    if call["tries"] > MAX_TRIES:
        call["state"] = "done"
        call["data"]["gave_up"] = True  # she didn't get through: the scheduler calls again
        return Turn(say(lang, "goodbye_retry"), done=True)
    key, values = call["data"]["prompt"]
    parts = [say(lang, lead or ("bad_input" if call["tries"] == 1 else "bad_input_2"), **lead_values),
             say(lang, key, **values)]
    if call["tries"] == MAX_TRIES and call["data"].get("hint"):
        parts.append(say(lang, call["data"]["hint"]))
    return Turn(" ".join(parts))


def _finish(call: dict, key: str, effect: tuple[str, dict] | None, **values) -> Turn:
    call["state"] = "done"
    return Turn(say(call["lang"], key, **values), done=True, effect=effect)


NUMBER_STATES = {"count", "absent_days", "fewer", "pin"}  # multi-digit answers, ended by # or a pause
SECRET_STATES = {"pin"}  # keypad only: no audio to the speech service, digits never logged
PIN_OK, PIN_BAD = "pin:ok", "pin:bad"  # calls.call_input checks the PIN and passes only the result


def wants_number(call: dict) -> bool:
    """True when the call is waiting for a count; otherwise a single key answers."""
    return call["state"] in NUMBER_STATES


def is_secret(call: dict) -> bool:
    return call["state"] in SECRET_STATES


def _usable(call: dict, speech: str) -> bool:
    st = call["state"]
    if st in NUMBER_STATES:
        return numbers.parse(speech) is not None or (st == "count" and _wants_leave(speech))
    if st == "absent_reason":
        return _reason(None, speech) is not None
    if st == "confirm":
        return numbers.parse(speech) is not None or _key(None, speech) is not None
    if st == "vote":
        return _wants_repeat(speech) or _key(None, speech) is not None
    if st == "heard":
        return _wants_repeat(speech) or bool(_words(speech) & (YES | NO))
    return _key(None, speech) is not None


def _filler(call: dict, speech: str | None) -> bool:
    """'hmm', 'हाँ' while we wait for a count, a cough the recogniser wrote down: keep listening."""
    if speech is None or _usable(call, speech):
        return False
    if len(numbers._TOKEN.findall(speech)) > MAX_FILLER_WORDS:
        return False
    call["ignored"] = call.get("ignored", 0) + 1
    return call["ignored"] <= MAX_IGNORED


def step(call: dict, digits: str | None = None, speech: str | None = None) -> Turn:
    """Advance a call by one input. The first call to step (with no input) gives the greeting.
    No input at all (digits and speech both None) means she stayed silent."""
    if call["state"] == "done":
        raise ValueError("call has ended")
    if call["state"] != "start":
        if digits is None and speech is None:
            return _retry(call, "no_input")
        if digits is None and is_secret(call):  # she said her PIN aloud: ask for the keypad, no penalty
            return Turn(" ".join([say(call["lang"], "pin_keypad"), say(call["lang"], "statement_reask")]))
        if digits is None and _filler(call, speech):
            return Turn("", listen=True)
    flows = {"checkin": _checkin, "accept": _accept, "offer": _offer, "statement": _statement, "account": _account,
             "leader": _leader}
    return flows[call["flow"]](call, digits, speech)


def _checkin(call, digits, speech) -> Turn:
    c, st = call["ctx"], call["state"]
    if st == "start":
        return _ask(call, "count", "checkin_ask", retry="checkin_reask", hint="hint_number",
                    name=c["name"], product=c["product"])
    if st == "count":
        if (digits and digits.startswith("*")) or _wants_leave(speech):
            return _ask(call, "absent_days", "absent_days", retry="absent_days_reask", hint="hint_number")
        n = parse_number(digits, speech)
        if n is None:
            return _retry(call)
        left = c["committed"] - c["made_before"]
        if n > left:
            return _retry(call, "too_many", left=left)
        call["data"]["n"] = n
        # An unusually high count is not refused: she may have had help. The read-back says so.
        return _ask(call, "confirm", "readback_high" if n > c["max_per_day"] else "readback",
                    retry="confirm_reask", hint="hint_yesno", n=n)
    if st == "confirm":
        k, again = _confirm(call, digits, speech)
        if again is not None:
            call["state"] = "count"
            return _checkin(call, digits, speech)
        if k == "1":
            n = call["data"]["n"]
            return _finish(call, "checkin_saved" if n else "checkin_saved_zero", ("checkin.count", {"made": n}),
                           total=c["made_before"] + n, committed=c["committed"])
        if k == "2":
            return _ask(call, "count", "checkin_reask", hint="hint_number")
        return _retry(call)
    if st == "absent_days":
        n = parse_number(digits, speech)
        if n is None or not 1 <= n <= MAX_ABSENT_DAYS:
            return _retry(call)
        call["data"]["days"] = n
        return _ask(call, "absent_reason", "absent_reason", hint="hint_reason")
    if st == "absent_reason":
        reason = _reason(digits, speech)
        if reason is None:
            return _retry(call)
        days = call["data"]["days"]
        return _finish(call, "absent_saved", ("checkin.absent", {"days": days, "reason": reason}), days=days)
    raise ValueError(f"bad state {st}")


def _accept(call, digits, speech) -> Turn:
    c, st = call["ctx"], call["state"]
    if st == "start":
        return _ask(call, "choice", "accept_ask", retry="accept_reask", hint="hint_accept", name=c["name"],
                    product=c["product"], n=c["n"], day=c["day"], month=c["month"])
    if st == "choice":
        k = _key(digits, speech)
        if k == "1":
            return _finish(call, "accept_saved", ("accept", {"accept": c["n"]}), n=c["n"])
        if k == "2":
            return _ask(call, "fewer", "fewer_ask", retry="fewer_reask", hint="hint_number")
        return _retry(call)
    if st == "fewer":
        n = parse_number(digits, speech)
        if n is None:
            return _retry(call)
        if n >= c["n"]:
            return _retry(call, "fewer_limit", n=c["n"])
        call["data"]["n"] = n
        return _ask(call, "confirm", "readback", retry="confirm_reask", hint="hint_yesno", n=n)
    if st == "confirm":
        k, again = _confirm(call, digits, speech)
        if again is not None:
            call["state"] = "fewer"
            return _accept(call, digits, speech)
        if k == "1":
            n = call["data"]["n"]
            return _finish(call, "accept_saved" if n else "accept_none", ("accept", {"accept": n}), n=n)
        if k == "2":
            return _ask(call, "fewer", "fewer_reask", hint="hint_number")
        return _retry(call)
    raise ValueError(f"bad state {st}")


def _offer(call, digits, speech) -> Turn:
    c, st = call["ctx"], call["state"]
    if st == "start":
        if c["giver"] is None:
            return _ask(call, "choice", "reserve_ask", retry="offer_reask", hint="hint_yesno",
                        name=c["name"], n=c["n"], product=c["product"])
        return _ask(call, "choice", "offer_ask", retry="offer_reask", hint="hint_yesno",
                    name=c["name"], giver=c["giver"], n=c["n"], product=c["product"])
    if st == "choice":
        k = _key(digits, speech)
        if k == "1":
            return _finish(call, "offer_yes", ("transfer", {"accept": True}), n=c["n"])
        if k == "2":
            return _finish(call, "offer_no", ("transfer", {"accept": False}))
        return _retry(call)
    raise ValueError(f"bad state {st}")


def _statement_text(call: dict) -> str:
    c, lang = call["ctx"], call["lang"]
    parts = [say(lang, "statement_body", made=c["made"], paid=c["paid"], amount=money(lang, c["share"]))]
    if c["made"] > c["paid"]:
        parts.append(say(lang, "statement_rejects", not_paid=c["made"] - c["paid"]))
    return " ".join(parts)


def prepared_texts(call: dict) -> list[str]:
    """Per-call text worth rendering before the phone rings, besides the greeting: her statement,
    so it plays the moment her PIN is right."""
    texts = {"statement": _statement_text, "account": _account_text}
    return [texts[call["flow"]](call)] if call["flow"] in texts else []


def _wrong_pin(call: dict) -> Turn:
    call["data"]["pin_fails"] += 1
    if call["data"]["pin_fails"] >= MAX_PIN_TRIES:
        call["state"] = "done"
        return Turn(say(call["lang"], "pin_locked"), done=True, effect=("pin.failed", {}))
    call["state"], call["tries"] = "pin", 0
    return Turn(say(call["lang"], "pin_wrong") + " " + say(call["lang"], "statement_reask"), effect=("pin.failed", {}))


def _statement(call, digits, speech) -> Turn:
    """PIN, then her statement, then her vote. The PIN is checked by the caller (calls.call_input)."""
    c, st = call["ctx"], call["state"]
    if st == "start":
        call["data"]["pin_fails"] = 0
        return _ask(call, "pin", "statement_ask", retry="statement_reask", name=c["name"], product=c["product"])
    if st == "pin":
        if digits == PIN_OK:
            turn = _ask(call, "vote", "vote_ask", retry="vote_reask", hint="hint_vote")
            return Turn(_statement_text(call) + " " + turn.say, effect=("statement.heard", {}))
        return _wrong_pin(call)
    if st == "vote":
        if digits == "3" or (not digits and _wants_repeat(speech)):
            return Turn(_statement_text(call) + " " + say(call["lang"], "vote_reask"))
        k = _key(digits, speech)
        if k == "1":
            return _finish(call, "vote_yes", ("vote", {"vote": "approve"}))
        if k == "2":
            return _finish(call, "vote_no", ("vote", {"vote": "dispute"}))
        return _retry(call)
    raise ValueError(f"bad state {st}")


def _account_text(call: dict) -> str:
    c = call["ctx"]
    if c["method"] == "bank":
        return say(call["lang"], "account_bank", tail=c["tail"])
    return say(call["lang"], "account_upi", start=c["start"], handle=c["handle"])


def _account(call, digits, speech) -> Turn:
    """PIN, then the account her leader proposed, then yes or no. Nothing is paid there before her yes."""
    c, st = call["ctx"], call["state"]
    if st == "start":
        call["data"]["pin_fails"] = 0
        return _ask(call, "pin", "account_ask", retry="statement_reask", name=c["name"], by=c["by"])
    if st == "pin":
        if digits == PIN_OK:
            turn = _ask(call, "confirm_account", "account_confirm", retry="account_reask", hint="hint_yesno")
            return Turn(_account_text(call) + " " + turn.say)
        return _wrong_pin(call)
    if st == "confirm_account":
        k = _key(digits, speech)
        if k == "1":
            return _finish(call, "account_yes", ("account", {"accept": True}))
        if k == "2":
            return _finish(call, "account_no", ("account", {"accept": False}))
        return _retry(call)
    raise ValueError(f"bad state {st}")


def _leader_text(call: dict) -> str:
    lang, lines = call["lang"], []
    for it in call["ctx"]["items"]:
        if it["kind"] == "away":
            lines.append(say(lang, "leader_away_1" if it["days"] == 1 else "leader_away", member=it["name"],
                             days=it["days"]))
        elif it["kind"] == "behind":
            lines.append(say(lang, "leader_behind", member=it["name"], short=it["short"]))
        elif it["kind"] == "caught_up":
            lines.append(say(lang, "leader_caught_up", member=it["name"]))
    gone = [it["name"] for it in call["ctx"]["items"] if it["kind"] == "unreached"]
    if gone:
        names = gone[0] if len(gone) == 1 else f"{', '.join(gone[:-1])} {AND.get(lang, AND['en'])} {gone[-1]}"
        lines.append(say(lang, "leader_unreached", members=names))
    return " ".join(lines)


def _leader(call, digits, speech) -> Turn:
    """The morning call to a group leader: what she hasn't been told about her members yet. It counts
    as told only when she says she heard it; a hang-up before that is a missed call, tried again."""
    c, st = call["ctx"], call["state"]
    if st == "start":
        turn = _ask(call, "heard", "leader_heard", retry="leader_heard_reask", hint="hint_heard")
        return Turn(" ".join([say(call["lang"], "leader_ask", name=c["name"], product=c["product"]),
                              _leader_text(call), turn.say]))
    if st == "heard":
        if digits == "3" or (not digits and _wants_repeat(speech)):
            return Turn(_leader_text(call) + " " + say(call["lang"], "leader_heard_reask"))
        # Words only: a name or count she says back ("ಒಂದು", "three") must not count as a keypress.
        if (digits or "")[:1] == "1" or (not digits and speech and _words(speech) & YES and not _words(speech) & NO):
            return _finish(call, "leader_bye", ("leader.told", {}))
        return _retry(call)
    raise ValueError(f"bad state {st}")
