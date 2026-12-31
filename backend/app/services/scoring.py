"""Decides how good a lead is. Pure functions: no database and no network.

Whatever a model says is checked against the buyer's own words. If anything does not match,
the lead becomes Warm with "needs manual review". Unsure means Warm, never Cold.
"""

import json
import math
import re
import unicodedata
from pathlib import Path
from typing import Any, NamedTuple

from app.services.places import normal_state, places_in

WARM, HOT = 45, 70
NO_QUANTITY = "quantity not specified"
REVIEW = "needs manual review"
SPAM_WORDS = ("job work", "loan", "insurance")
PROMPT = (Path(__file__).parent.parent / "prompts" / "scoring.txt").read_text(encoding="utf-8")
SCHEMA = {
    "type": "object",
    "properties": {
        "score": {"type": "integer"},
        "tier": {"type": "string", "enum": ["hot", "warm", "cold", "spam"]},
        "reason": {"type": "string"},
        "quantity_extracted": {"type": "string"},
        "city_extracted": {"type": "string"},
    },
    "required": ["score", "tier", "reason", "quantity_extracted", "city_extracted"],
    "additionalProperties": False,
}

_UNITS = (
    r"kilograms?|kilos?|kgs?|grams?|gms?|metric tons?|tonnes?|tons?|mt|quintals?|litres?|liters?|"
    r"ltrs?|ml|pcs|pieces?|nos|units?|bags?|box(?:es)?|cartons?|sets?|met(?:re|er)s?|mtrs?|feet|ft|"
    r"rolls?|pairs?|dozens?|packets?|drums?|bottles?|sheets?|किलो|टन|पीस|नग|लीटर|बैग"
)
_QUANTITY = re.compile(
    rf"\d[\d,]*(?:\.\d+)?\s*(?:(?:hundred|thousand|lakhs?|k)\s*)?(?:{_UNITS})(?!\w)", re.IGNORECASE
)
_LABELLED = re.compile(r"\b(?:quantity|qty)\s*[:=-]?\s*(\d[\d,]*(?:\.\d+)?)", re.IGNORECASE)
_URGENT = re.compile(r"\b(?:urgent(?:ly)?|immediate(?:ly)?|asap|turant|jaldi)\b|तुरंत|जल्दी", re.I)
_NOT_URGENT = re.compile(
    r"\b(?:not|no|nothing)\s+(?:an?\s+|so\s+|very\s+)?(?:urgent|urgency)", re.I
)
_NUMBER_WORDS = re.compile(
    r"\b(one(?![\s-]?time)|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|"
    r"twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundreds?|thousands?|lakhs?|crores?|"
    r"dozens?|half|double)\b"
)


class Enquiry(NamedTuple):
    text: str
    product: str
    city: str
    state: str | None
    has_phone: bool
    is_repeat: bool
    category: str
    catalogue: str
    delivery_states: list[str]
    min_order_value: int | None

    @property
    def source(self) -> str:
        """Everything a reason may refer to."""
        return "\n".join((self.text, self.product, self.city, self.state or ""))


class Score(NamedTuple):
    score: int
    tier: str
    reason: str
    quantity: str | None
    city: str | None
    unsure: bool = False


def redact(text: str) -> str:
    """Remove emails and phone numbers before the text leaves our system."""
    text = re.sub(r"\S+@\S+", "[email]", text)
    return re.sub(r"\+?\d(?:[\s().-]{0,2}\d){9,14}(?!\d)", "[phone]", text)


def western_digits(text: str) -> str:
    return "".join(str(unicodedata.digit(c)) if c.isdigit() else c for c in text)


def numbers_in(text: str) -> set[str]:
    """Comparable numbers: "1,000", "1000.0" and "१०००" are all "1000"."""
    found = {c for c in text if c.isnumeric() and not c.isdigit()}  # such as ½
    for number in re.findall(r"\d[\d,]*(?:\.\d+)?", western_digits(text)):
        whole, _, part = number.replace(",", "").partition(".")
        part = part.rstrip("0")
        found.add((whole.lstrip("0") or "0") + (f".{part}" if part else ""))
    return found


def number_words_in(text: str) -> set[str]:
    return {word.rstrip("s") for word in _NUMBER_WORDS.findall(text.casefold())}


def find_quantity(text: str) -> str | None:
    match = _QUANTITY.search(text)
    if match:
        return " ".join(match[0].split())
    match = _LABELLED.search(text)
    return match[1].rstrip(",") if match else None


def is_urgent(text: str) -> bool:
    return bool(_URGENT.search(text)) and not _NOT_URGENT.search(text)


def is_clearly_spam(e: Enquiry) -> bool:
    text = e.text.casefold()
    sells = f"{e.product} {e.catalogue}".casefold()  # a firm that does job work wants such leads
    for word in SPAM_WORDS:
        if re.search(rf"\b{word}s?\b", text) and word not in sells:
            return True
    return "please share price list" in text and not find_quantity(e.text) and not e.has_phone


def build_prompt(e: Enquiry) -> str:
    values = {
        "category": e.category,
        "min_order_value": str(e.min_order_value or "not set"),
        "product": json.dumps(e.product[:200], ensure_ascii=False),
        "city": json.dumps(e.city[:100], ensure_ascii=False),
        "requirement_text": json.dumps(e.text[:2000], ensure_ascii=False),
    }
    # One pass, so that text from the buyer is never treated as a placeholder
    return re.sub(r"\{(\w+)\}", lambda m: values.get(m[1], m[0]), PROMPT)


def by_rules(e: Enquiry) -> Score:
    """Used without a model: when the budget is used up, or no provider answers."""
    quantity = find_quantity(e.text)
    if is_clearly_spam(e) and quantity is None:
        return Score(10, "spam", "not a product enquiry", None, None)
    if quantity is None:
        reason = ", ".join(filter(None, (NO_QUANTITY, e.city)))
        return Score(WARM, "warm", reason, None, None, unsure=True)
    urgent = is_urgent(e.text)
    score = 50 + (10 if urgent else 0) + (10 if e.city else 0)
    reason = ", ".join(filter(None, (quantity, e.city, "urgent" if urgent else "")))
    return Score(score, "", reason, quantity, None)


def review() -> Score:
    return Score(WARM, "warm", REVIEW, None, None, unsure=True)


def check(data: dict[str, Any], e: Enquiry) -> Score:
    """Accept a model's answer only if every fact in it comes from the buyer."""
    score, tier, reason = data.get("score"), data.get("tier"), data.get("reason")
    if (
        not isinstance(score, int | float)
        or isinstance(score, bool)
        or not math.isfinite(score)
        or tier not in ("hot", "warm", "cold", "spam")
        or not isinstance(reason, str)
    ):
        return review()
    reason = " ".join(reason.replace("\x00", "").encode("utf-8", "replace").decode().split())
    allowed_places = places_in(e.source) | places_in(" ".join(e.delivery_states))
    if (
        not reason
        or numbers_in(reason) - numbers_in(e.source)
        or number_words_in(reason) - number_words_in(e.source)
        or places_in(reason) - allowed_places
    ):
        return review()

    quantity, city = data.get("quantity_extracted"), data.get("city_extracted")
    quantity = " ".join(quantity.split())[:100] if isinstance(quantity, str) else ""
    in_text = " ".join(e.text.casefold().split())
    known = quantity.casefold() in in_text or (
        numbers_in(quantity) and numbers_in(quantity) <= numbers_in(e.text)
    )
    quantity = quantity if quantity and known else find_quantity(e.text)
    city = " ".join(city.split()) if isinstance(city, str) else ""
    if city and city.casefold() not in in_text:
        if city.casefold() in reason.casefold() and city.casefold() not in e.source.casefold():
            return review()
        city = ""

    if tier == "spam":
        if not is_clearly_spam(e):
            return review()
        return Score(min(int(score), 10), "spam", shorten(reason), quantity, None)
    says_missing = NO_QUANTITY in reason.casefold()
    if quantity and says_missing:
        reason = by_rules(e).reason
    elif not quantity and not says_missing:
        reason = f"{shorten(reason)}, {NO_QUANTITY}"
    score = max(0, min(100, int(score)))
    if tier == "warm":
        score = max(WARM, min(HOT - 1, score))
    return Score(score, "", shorten(reason, 24), quantity, city or None)


def shorten(reason: str, words: int = 20) -> str:
    parts = reason.split()
    return reason if len(parts) <= words else " ".join(parts[:words]) + "…"


def finish(s: Score, e: Enquiry) -> Score:
    """The exact rules, which are not left to a model: delivery area, repeat buyers, tiers."""
    if s.tier == "spam":
        return s
    score, notes = s.score, [s.reason]
    delivers_to = {normal_state(state) for state in e.delivery_states}
    state = normal_state(e.state)
    if state and delivers_to and state not in delivers_to:
        score -= 15
        notes.append("outside your delivery states")
    if e.is_repeat:
        score += 5
        notes.append("repeat buyer")
    score = max(WARM if s.unsure else 0, min(100, score))
    tier = "hot" if score >= HOT else "warm" if score >= WARM else "cold"
    if s.unsure:
        tier, score = "warm", min(score, HOT - 1)
    return s._replace(score=score, tier=tier, reason=", ".join(notes))
