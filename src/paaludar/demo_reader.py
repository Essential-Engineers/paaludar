"""The demo's stand-in for the Lyzr order reader. It calls nobody: it reads lines written as
"Label: value", so a visitor can change the sample order and see her change come through. Its answer
has the shape of the agent's (intake.SCHEMA) and goes through the same checks in intake.py."""

import re
from datetime import datetime

NAME = "simulated"
NOTE = "Simulated reading: the demo reads labelled lines and does not call an AI service."
LABELS = {
    "buyer": ("buyer", "from", "bill to"),
    "product": ("product", "item"),
    "quantity": ("quantity", "qty", "pieces"),
    "price_per_piece_rupees": ("price per piece", "price a piece", "rate"),
    "material_per_piece_rupees": ("material per piece", "material a piece"),
    "overhead_total_rupees": ("other costs", "overhead"),
    "due": ("delivery by", "due", "due date", "delivery date"),
}
SPEC = ("size", "colour", "fabric", "print", "packing", "stitching")
DATES = ("%d %B %Y", "%d %b %Y", "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d")


def _value(name: str, words: str):
    if name in ("buyer", "product"):
        return words
    if name == "due":
        for f in DATES:
            try:
                return datetime.strptime(words, f).date().isoformat()
            except ValueError:
                continue
        return None
    m = re.search(r"\d[\d,]*(?:\.\d+)?", words)
    if m is None:
        return None
    number = m.group().replace(",", "")
    if name == "quantity":
        return int(number) if number.isdigit() else None
    return number


class DemoReader:
    def ask(self, agent_id: str, message: str, assets: list[str] | None = None) -> dict:
        source = message.partition("<<<")[2].rpartition(">>>")[0]
        lines = {}
        for line in source.splitlines():
            label, colon, words = line.partition(":")
            if colon and words.strip():
                lines.setdefault(label.strip().casefold(), words.strip())
        out: dict = {}
        for name, labels in LABELS.items():
            quote = next((lines[x] for x in labels if x in lines), None)
            value = _value(name, quote) if quote else None
            out[name] = {"value": value, "quote": quote if value is not None else None}
        out["spec"] = [{"name": x, "value": lines[x], "quote": lines[x]} for x in SPEC if x in lines]
        out["notes"] = NOTE
        return out
