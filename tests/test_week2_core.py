from paaludar.core import progress
from paaludar.ivr import dialog

P = progress.MemberProgress


def test_rate_uses_prior_until_two_days():
    assert progress.rate(P("a", 300, 5, 1, prior_rate=20)) == 20
    assert progress.rate(P("a", 300, 10, 2, prior_rate=20)) == 14  # 0.6 x 20 + 0.4 x 5


def test_plan_moves_from_short_to_spare():
    members = [
        P("a", 300, 0, 3, prior_rate=20),  # rate 12, 16 days -> can make 192, short 108
        P("b", 300, 75, 3, prior_rate=25),  # 25/day x 16 = 400 vs 225 remaining: spare 175 -> 157
        P("c", 300, 60, 3, prior_rate=20, days_out=4),  # absent: never a receiver
    ]
    plan = progress.plan_moves(members, days_left=16)
    assert plan.short == {"a": 108}
    assert plan.moves == [progress.Move("a", "b", 108)]
    assert plan.unplaced == 0


def test_plan_moves_reports_unplaced_when_group_is_full():
    members = [P("a", 300, 0, 3, prior_rate=20), P("b", 300, 60, 3, prior_rate=20)]
    plan = progress.plan_moves(members, days_left=16)
    assert plan.short["a"] == 108 and plan.unplaced == 108 - 72  # b: 320 - 240 = 80 spare, 90% = 72


def test_small_gaps_are_ignored():
    assert progress.plan_moves([P("a", 300, 100, 5, prior_rate=20)], days_left=10).short == {}


def _checkin_call(lang="kn"):
    call = dialog.new_call("checkin", lang, {"name": "Lakshmi", "product": "ಬಟ್ಟೆ ಚೀಲ", "committed": 300,
                                              "made_before": 40, "max_per_day": 60})
    first = dialog.step(call)
    return call, first


def test_checkin_reads_back_before_saving():
    call, first = _checkin_call()
    assert "Lakshmi" in first.say and not first.done
    t = dialog.step(call, digits="18#")
    assert "18" in t.say and t.effect is None
    t = dialog.step(call, digits="2")  # she wants to say it again
    assert t.effect is None and call["state"] == "count"
    dialog.step(call, speech="೧೭")  # Kannada digits from ASR
    t = dialog.step(call, digits="1")
    assert t.done and t.effect == ("checkin.count", {"made": 17})
    assert "57" in t.say and "300" in t.say


def test_checkin_explains_a_count_above_her_share_then_gives_up():
    call, _ = _checkin_call("en")
    t = dialog.step(call, digits="900#")
    assert t.say.startswith("Your share has only 260 left")
    t = dialog.step(call, digits="abc")
    assert t.say.startswith("Sorry") and "press hash" in t.say  # second miss offers the keypad
    t = dialog.step(call)  # silence
    assert t.done and t.effect is None


def test_high_count_is_confirmed_not_refused():
    call, _ = _checkin_call("hi")
    t = dialog.step(call, speech="80")  # above max_per_day 60, within her share
    assert "ज़्यादा" in t.say and call["state"] == "confirm"
    assert dialog.step(call, speech="हाँ जी").effect == ("checkin.count", {"made": 80})


def test_fillers_are_ignored_then_count_as_a_miss():
    call, _ = _checkin_call("kn")
    for _ in range(dialog.MAX_IGNORED):
        t = dialog.step(call, speech="ಹ್ಞೂ.")
        assert t.listen and t.say == "" and call["tries"] == 0
    assert not dialog.step(call, speech="ಹ್ಞೂ.").listen and call["tries"] == 1
    assert dialog.step(call, speech="ಹದಿನೆಂಟು").say.startswith("ಸರಿ, 18")  # a real answer resets nothing it shouldn't


def test_yes_while_waiting_for_a_count_is_a_filler():
    call, _ = _checkin_call("hi")
    assert dialog.step(call, speech="हाँ").listen


def test_readback_understands_repeat_and_correction():
    call, _ = _checkin_call("hi")
    dialog.step(call, speech="अठारह")
    t = dialog.step(call, speech="नहीं, सत्रह")  # a different number replaces the first
    assert "17" in t.say and call["state"] == "confirm"
    t = dialog.step(call, speech="सत्रह")  # repeating it is a yes
    assert t.effect == ("checkin.count", {"made": 17})


def test_negative_wins_over_yes_word():
    call, _ = _checkin_call("hi")
    dialog.step(call, speech="18")
    dialog.step(call, speech="सही नहीं है")
    assert call["state"] == "count"


def test_spoken_leave_and_reason():
    call, _ = _checkin_call("hi")
    dialog.step(call, speech="कल से छुट्टी चाहिए")
    assert call["state"] == "absent_days"
    dialog.step(call, speech="तीन दिन")
    t = dialog.step(call, speech="खेत में काम है")
    assert t.effect == ("checkin.absent", {"days": 3, "reason": "farm work"})


def test_absence_flow():
    call, _ = _checkin_call("hi")
    dialog.step(call, digits="*")
    dialog.step(call, digits="3#")
    t = dialog.step(call, digits="1")
    assert t.done and t.effect == ("checkin.absent", {"days": 3, "reason": "illness"})


def test_accept_fewer():
    call = dialog.new_call("accept", "en", {"name": "Asha", "product": "cloth bag", "n": 250, "day": 15, "month": "December"})
    assert "250" in dialog.step(call).say
    dialog.step(call, digits="2")
    assert dialog.step(call, digits="250#").say.startswith("Your share is 250")  # fewer must be less
    dialog.step(call, digits="200#")
    t = dialog.step(call, digits="1")
    assert t.effect == ("accept", {"accept": 200})


def test_moves_go_to_fewest_receivers():
    members = [P("a", 300, 0, 3, prior_rate=20)] + [P(f"r{i}", 300, 60, 3, prior_rate=r) for i, r in enumerate([30, 26, 22])]
    plan = progress.plan_moves(members, days_left=16)
    assert plan.short == {"a": 108}
    assert [(m.to_member, m.pieces) for m in plan.moves] == [("r0", 108)]  # r0 has 216 spare
