"""Reject any model-written message whose numbers differ from the source numbers.

Models write messages with numbers as digits; TTS reads them out. Kannada and
Devanagari digits are accepted (Python's int() reads any Unicode decimal digit).
"""

import re

_NUMBER = re.compile(r"\d+(?:,\d+)*(?:\.\d+)?")


def numbers_in(text: str) -> list[str]:
    out = []
    for m in _NUMBER.finditer(text):
        whole, _, frac = m.group().replace(",", "").partition(".")
        n = str(int(whole))
        if frac and int(frac):
            n += "." + str(int(frac[::-1]))[::-1]
        out.append(n)
    return out


def check(text: str, required: list[int | str]) -> tuple[bool, str]:
    """Every number in the text must be a source number, and every source number must appear."""
    want = {n for r in required for n in numbers_in(str(r))}
    got = numbers_in(text)
    extra = [n for n in got if n not in want]
    missing = sorted(want - set(got))
    if extra:
        return False, f"unexpected numbers {extra}"
    if missing:
        return False, f"missing numbers {missing}"
    return True, "ok"
