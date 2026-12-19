"""What a member can make, and which trade an order needs.

An order goes only to groups with active members in its trade, and only those members get a number.
The trade of a new order is guessed here from the product's words (code, not a model); the office
bearer confirms or changes it before saving.
"""

import re

TRADES = {
    "tailoring": "Tailoring and stitched goods",
    "embroidery": "Embroidery",
    "food": "Food processing",
    "crafts": "Handicrafts",
    "weaving": "Handloom weaving",
}

# Checked in this order: "embroidered cotton bags" needs embroiderers, not only tailors.
WORDS = {
    "embroidery": ["embroider", "kasuti", "zari", "chikan"],
    "weaving": ["handloom", "woven", "weav", "saree", "sari"],
    "food": ["pickle", "papad", "masala", "spice", "snack", "chikki", "laddu", "ladoo", "millet", "flour", "jam",
             "honey", "sweet", "murukku", "chutney", "food"],
    "crafts": ["basket", "toy", "candle", "agarbatti", "incense", "pottery", "terracotta", "bamboo", "leaf plate",
               "doll", "craft", "jewel"],
    "tailoring": ["bag", "shirt", "uniform", "kurta", "blouse", "apron", "mask", "cushion", "pillow", "bedsheet",
                  "curtain", "garment", "stitch", "tailor", "cloth", "frock", "petticoat", "nighty", "pouch", "tote"],
}


def label(trade: str) -> str:
    return TRADES.get(trade, trade)


def guess(product: str | None) -> str | None:
    """The trade whose words appear in the product, or None (the office bearer picks)."""
    text = (product or "").lower()
    for trade, words in WORDS.items():
        if any(re.search(r"\b" + re.escape(w), text) for w in words):
            return trade
    return None


def problem(trades: list[str]) -> str | None:
    if not trades:
        return "choose at least one trade"
    if bad := [t for t in trades if t not in TRADES]:
        return f"unknown trade: {', '.join(bad)}"
    if len(set(trades)) != len(trades):
        return "a trade is listed twice"
    return None
