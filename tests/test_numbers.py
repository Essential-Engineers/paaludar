import pytest

from paaludar.ivr import dialog, numbers, scripts

KN = {
    7: "ಏಳು", 18: "ಹದಿನೆಂಟು", 21: "ಇಪ್ಪತ್ತೊಂದು", 23: "ಇಪ್ಪತ್ಮೂರು", 96: "ತೊಂಬತ್ತಾರು",
    100: "ನೂರು", 212: "ಇನ್ನೂರ ಹನ್ನೆರಡು", 1000: "ಸಾವಿರ", 2496: "ಎರಡು ಸಾವಿರದ ನಾನೂರ ತೊಂಬತ್ತಾರು",
    1_00_000: "ಒಂದು ಲಕ್ಷ",
}
HI = {18: "अठारह", 212: "दो सौ बारह", 2496: "दो हज़ार चार सौ छियानवे", 99: "निन्यानवे"}


@pytest.mark.parametrize("n,words", KN.items())
def test_kannada_words(n, words):
    assert numbers.to_words(n, "kn") == words
    assert numbers.parse(words) == n


@pytest.mark.parametrize("n,words", HI.items())
def test_hindi_words(n, words):
    assert numbers.to_words(n, "hi") == words
    assert numbers.parse(words) == n


@pytest.mark.parametrize("lang", ["kn", "hi", "en"])
def test_round_trip_every_number_to_ten_thousand(lang):
    for n in range(10_001):
        assert numbers.parse(numbers.to_words(n, lang)) == n, n


def test_parse_variants_and_noise():
    assert numbers.parse("ಇಪ್ಪತ್ತು ಮೂರು") == 23  # spaced, without sandhi
    assert numbers.parse("ಹದಿನೆಂಟು ಮಾಡಿದೆ.") == 18  # extra words ignored
    assert numbers.parse("दो हजार") == 2000  # without nukta
    assert numbers.parse("पांच") == 5
    assert numbers.parse("ಒಂದು ನೂರು ಇಪ್ಪತ್ತು") == 120
    assert numbers.parse("ಹದಿನೆಂಟು ಅಲ್ಲ ಇಪ್ಪತ್ತು") is None  # two numbers: ask again
    assert numbers.parse("ಗೊತ್ತಿಲ್ಲ") is None
    assert numbers.parse("ಇಲ್ಲ ಇವತ್ತು ಏನೂ ಆಗಿಲ್ಲ।") == 0
    assert numbers.parse("आज कुछ नहीं बना") == 0


def test_digits_from_asr():
    assert numbers.parse("ಇವತ್ತು 18 ಮಾಡಿದೆ.") == 18  # Sarvam returns digits
    assert numbers.parse("2,496 ರೂಪಾಯಿ") == 2496
    assert numbers.parse("2 ಸಾವಿರ") == 2000
    assert numbers.parse("೨೧೨") == 212
    assert numbers.parse("18.5") is None


def test_spelling_variants_but_no_guessing():
    assert numbers.parse("ಇವತ್ತು ಇಪ್ಪತ್ತೆರೆಡು ಮಾಡಿದೆ।") == 22  # seen from an ASR model
    assert numbers.parse("ಎರೆಡು") == 2 and numbers.parse("ತೊಂಭತ್ತು") == 90
    assert numbers.parse("ಇವತ್ತು ಮಾಡಿದೆ") is None  # ಇವತ್ತು (today) is one letter from ಐವತ್ತು (50)


def test_verbalize_for_tts():
    assert numbers.verbalize("ನೀವು 18 ಎಂದು ಹೇಳಿದಿರಿ. ಸರಿ ಇದ್ದರೆ 1 ಒತ್ತಿ", "kn") == \
        "ನೀವು ಹದಿನೆಂಟು ಎಂದು ಹೇಳಿದಿರಿ. ಸರಿ ಇದ್ದರೆ ಒಂದು ಒತ್ತಿ"
    assert numbers.verbalize("2,496 रुपये", "hi") == "दो हज़ार चार सौ छियानवे रुपये"


def test_dialog_understands_spoken_words():
    call = dialog.new_call("checkin", "kn", {"name": "Lakshmi", "product": "x", "committed": 300,
                                              "made_before": 0, "max_per_day": 60})
    dialog.step(call)
    assert "18" in dialog.step(call, speech="ಹದಿನೆಂಟು").say
    t = dialog.step(call, speech="ಹೌದು")
    assert t.effect == ("checkin.count", {"made": 18})


@pytest.mark.parametrize("lang", ["en", "kn", "hi"])
def test_taking_no_pieces_is_not_thanked_as_a_yes(lang):
    call = dialog.new_call("accept", lang, {"name": "Test", "product": "bags", "n": 9, "day": 8, "month": 2})
    dialog.step(call)
    for key in ("2", "0"):
        assert not dialog.step(call, digits=key).done
    end = dialog.step(call, digits="1")
    assert end.done and end.effect == ("accept", {"accept": 0})
    assert "0" not in end.say and end.say == scripts.say(lang, "accept_none")
