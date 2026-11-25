"""Numbers as spoken words in Kannada, Hindi and English, both directions.

TTS is given words, not digits, so every number is pronounced exactly. ASR
returns words, so spoken counts are parsed back here. Tables need native-speaker
review; parse() accepts common spelling variants.
"""

import re

KN_UNITS = ["ಸೊನ್ನೆ", "ಒಂದು", "ಎರಡು", "ಮೂರು", "ನಾಲ್ಕು", "ಐದು", "ಆರು", "ಏಳು", "ಎಂಟು", "ಒಂಬತ್ತು"]
KN_TEENS = ["ಹತ್ತು", "ಹನ್ನೊಂದು", "ಹನ್ನೆರಡು", "ಹದಿಮೂರು", "ಹದಿನಾಲ್ಕು", "ಹದಿನೈದು",
            "ಹದಿನಾರು", "ಹದಿನೇಳು", "ಹದಿನೆಂಟು", "ಹತ್ತೊಂಬತ್ತು"]
KN_TENS = {20: "ಇಪ್ಪತ್ತು", 30: "ಮೂವತ್ತು", 40: "ನಲವತ್ತು", 50: "ಐವತ್ತು",
           60: "ಅರವತ್ತು", 70: "ಎಪ್ಪತ್ತು", 80: "ಎಂಬತ್ತು", 90: "ತೊಂಬತ್ತು"}
KN_HUNDREDS = ["", "ನೂರು", "ಇನ್ನೂರು", "ಮುನ್ನೂರು", "ನಾನೂರು", "ಐನೂರು",
               "ಆರುನೂರು", "ಏಳುನೂರು", "ಎಂಟುನೂರು", "ಒಂಬೈನೂರು"]
# independent vowel -> vowel sign, for sandhi such as ಇಪ್ಪತ್ತು + ಒಂದು -> ಇಪ್ಪತ್ತೊಂದು
KN_VOWEL_SIGN = {"ಒ": "ೊ", "ಎ": "ೆ", "ಐ": "ೈ", "ಆ": "ಾ", "ಏ": "ೇ"}

HI_0_99 = (
    "शून्य एक दो तीन चार पाँच छह सात आठ नौ "
    "दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस "
    "बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस "
    "तीस इकतीस बत्तीस तैंतीस चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस "
    "चालीस इकतालीस बयालीस तैंतालीस चवालीस पैंतालीस छियालीस सैंतालीस अड़तालीस उनचास "
    "पचास इक्यावन बावन तिरपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ "
    "साठ इकसठ बासठ तिरसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर "
    "सत्तर इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उन्यासी "
    "अस्सी इक्यासी बयासी तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी "
    "नब्बे इक्यानवे बानवे तिरानवे चौरानवे पचानवे छियानवे सत्तानवे अट्ठानवे निन्यानवे"
).split()
assert len(HI_0_99) == 100

EN_UNITS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen "
            "fourteen fifteen sixteen seventeen eighteen nineteen").split()
EN_TENS = {20: "twenty", 30: "thirty", 40: "forty", 50: "fifty", 60: "sixty", 70: "seventy", 80: "eighty", 90: "ninety"}


def _kn_join(tens_word: str, unit_word: str) -> str:
    first = unit_word[0]
    if first in KN_VOWEL_SIGN:  # ಇಪ್ಪತ್ತು -> ಇಪ್ಪತ್ತ + ೊ + ಂದು
        return tens_word[:-1] + KN_VOWEL_SIGN[first] + unit_word[1:]
    return tens_word[:-2] + unit_word  # ಇಪ್ಪತ್ತು -> ಇಪ್ಪತ್ + ಮೂರು


def _kn_0_99(n: int) -> str:
    if n < 10:
        return KN_UNITS[n]
    if n < 20:
        return KN_TEENS[n - 10]
    tens, unit = n // 10 * 10, n % 10
    return KN_TENS[tens] if unit == 0 else _kn_join(KN_TENS[tens], KN_UNITS[unit])


def _en_0_99(n: int) -> str:
    if n < 20:
        return EN_UNITS[n]
    tens, unit = n // 10 * 10, n % 10
    return EN_TENS[tens] if unit == 0 else f"{EN_TENS[tens]} {EN_UNITS[unit]}"


def to_words(n: int, lang: str) -> str:
    """Indian grouping: lakh, thousand, hundred. Supports 0 to 99,99,999."""
    if not 0 <= n < 1_00_00_000:
        raise ValueError("out of range")
    if n == 0:
        return {"kn": KN_UNITS[0], "hi": HI_0_99[0]}.get(lang, "zero")
    lakh, thousand, hundred, rest = n // 1_00_000, n // 1000 % 100, n // 100 % 10, n % 100
    parts: list[str] = []
    if lang == "kn":
        # Oblique forms when more follows: ಸಾವಿರದ, ನೂರ, ಲಕ್ಷದ ("ಎರಡು ಸಾವಿರದ ನಾನೂರ ತೊಂಬತ್ತಾರು")
        if lakh:
            parts.append(f"{_kn_0_99(lakh)} {'ಲಕ್ಷದ' if n % 1_00_000 else 'ಲಕ್ಷ'}")
        if thousand:
            word = "ಸಾವಿರದ" if n % 1000 else "ಸಾವಿರ"
            parts.append(word if thousand == 1 and not lakh else f"{_kn_0_99(thousand)} {word}")
        if hundred:
            parts.append(KN_HUNDREDS[hundred][:-1] if rest else KN_HUNDREDS[hundred])
        if rest:
            parts.append(_kn_0_99(rest))
    elif lang == "hi":
        for value, word in ((lakh, "लाख"), (thousand, "हज़ार"), (hundred, "सौ")):
            if value:
                parts.append(f"{HI_0_99[value]} {word}")
        if rest:
            parts.append(HI_0_99[rest])
    else:
        for value, word in ((lakh, "lakh"), (thousand, "thousand"), (hundred, "hundred")):
            if value:
                parts.append(f"{_en_0_99(value)} {word}")
        if rest:
            parts.append(_en_0_99(rest))
    return " ".join(parts)


_DIGITS = re.compile(r"\d+(?:,\d+)*(?:\.\d+)?")
POINT = {"kn": "ಪಾಯಿಂಟ್", "hi": "दशमलव", "en": "point"}


def verbalize(text: str, lang: str) -> str:
    """Replace every number written in digits (any script) with words, for TTS."""
    def word(m: re.Match) -> str:
        whole, _, frac = m.group().replace(",", "").partition(".")
        out = to_words(int(whole), lang)
        if frac:
            out += f" {POINT.get(lang, 'point')} " + " ".join(to_words(int(d), lang) for d in frac)
        return out
    return _DIGITS.sub(word, text)


# ---- parsing ----

def _norm(s: str) -> str:
    # Hindi spelling variants: nukta dropped, chandrabindu as anusvara.
    return s.replace("़", "").replace("ँ", "ं")


SMALL: dict[str, int] = {}  # 0-99, any language
HUNDRED_WORDS: dict[str, int] = {}  # complete hundreds: ಇನ್ನೂರು = 200
SCALE = {"ನೂರು": 100, "ನೂರ": 100, "सौ": 100, "hundred": 100,
         "ಸಾವಿರ": 1000, "ಸಾವಿರದ": 1000, "हजार": 1000, "thousand": 1000,
         "ಲಕ್ಷ": 1_00_000, "ಲಕ್ಷದ": 1_00_000, "लाख": 1_00_000, "lakh": 1_00_000}

for _n in range(100):
    SMALL[_kn_0_99(_n)] = _n
    SMALL[_norm(HI_0_99[_n])] = _n
for _n in range(20):
    SMALL[EN_UNITS[_n]] = _n
for _t, _w in EN_TENS.items():
    SMALL[_w] = _t
for _h in range(2, 10):
    HUNDRED_WORDS[KN_HUNDREDS[_h]] = _h * 100
    HUNDRED_WORDS[KN_HUNDREDS[_h][:-1]] = _h * 100  # oblique
# Spoken and spelling variants seen from ASR (add more as real recordings come in)
SMALL.update({
    "ಸೊಮ್ನೆ": 0, "ಸೊನ್ನೇ": 0, "ಸೊನ್ನಿ": 0, "ಜೀರೋ": 0, "ಝೀರೋ": 0, "जीरो": 0, "zero": 0,
    "ಒಂಭತ್ತು": 9, "ಹತ್ತೊಂಭತ್ತು": 19,
    "छः": 6, "छे": 6, "छ": 6, "पांच": 5,
})
# No fuzzy matching: in Kannada one letter can change the number (ಇವತ್ತು "today" vs ಐವತ್ತು 50).
# Instead, known spelling drift is expanded across every compound word.
KN_SPELLINGS = [("ರಡು", "ರೆಡು"), ("ಂಬತ್ತು", "ಂಭತ್ತು")]
for _table in (SMALL, HUNDRED_WORDS):
    for _w, _v in list(_table.items()):
        for _a, _b in KN_SPELLINGS:
            if _a in _w:
                _table.setdefault(_w.replace(_a, _b), _v)

NOTHING = {"ಏನೂ", "ಏನು", "कुछ", "nothing"}  # with a negative: "ಏನೂ ಇಲ್ಲ", "कुछ नहीं"
_TOKEN = re.compile(r"[^\s,.!?।॥]+")


def _exact(tok: str) -> tuple[str, int] | None:
    if tok in SMALL:
        return "small", SMALL[tok]
    if tok in HUNDRED_WORDS:
        return "hundreds", HUNDRED_WORDS[tok]
    if tok in SCALE:
        return "scale", SCALE[tok]
    return None


def _value(tok: str) -> tuple[str, int] | None:
    if tok.isdecimal():
        return "num", int(tok)
    return _exact(_norm(tok))


def parse(text: str) -> int | None:
    """Spoken count -> int. Only one number may appear; otherwise None (ask again).

    Handles 'ಇನ್ನೂರ ಹನ್ನೆರಡು', 'ಇಪ್ಪತ್ತು ಮೂರು', 'दो सौ बारह', '212', 'two hundred twelve'.
    Words that are not numbers are ignored ('ಹದಿನೆಂಟು ಮಾಡಿದೆ').
    """
    text = re.sub(r"(?<=\d),(?=\d)", "", text)  # ASR may write 2,496
    if re.search(r"\d\.\d", text):
        return None  # counts are whole pieces; a decimal means we misheard
    runs: list[list[tuple[str, int]]] = []
    gap = True
    for tok in _TOKEN.findall(text.lower()):
        v = _value(tok)
        if v is None:
            gap = True
            continue
        if gap:
            runs.append([])
            gap = False
        runs[-1].append(v)
    if not runs and NOTHING & set(_TOKEN.findall(_norm(text.lower()))):
        return 0  # "ಏನೂ ಆಗಿಲ್ಲ", "कुछ नहीं": the read-back still confirms it
    if len(runs) != 1:
        return None
    total = current = 0
    for kind, v in runs[0]:
        if kind == "num":
            current += v
        elif kind in ("small", "hundreds"):
            current += v
        elif v == 100:
            current = (current or 1) * 100 if current < 10 else current + 100
        else:
            total += (current or 1) * v
            current = 0
    return total + current
