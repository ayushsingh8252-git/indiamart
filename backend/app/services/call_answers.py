"""Finds the buyer's answers in a call transcript. Pure functions.

Every value must be in the buyer's own words. A model may fill gaps, but cannot add facts.
"""

import json
import re
from pathlib import Path
from typing import Any

from app.services.places import places_in
from app.services.scoring import find_quantity, number_words_in, numbers_in, redact, western_digits
from app.services.voice import QUESTIONS, Turn

PROMPT = (Path(__file__).parent.parent / "prompts" / "call_answers.txt").read_text("utf-8")
NEEDED_BY = {"this_week": "this week", "this_month": "this month", "later": "later"}
ORDER_TYPES = {"one_time": "one-time order", "regular": "regular orders"}
SCHEMA = {
    "type": "object",
    "properties": {
        "quantity": {"type": "string"},
        "city": {"type": "string"},
        "needed_by": {"type": "string", "enum": [*NEEDED_BY, ""]},
        "budget": {"type": "string"},
        "order_type": {"type": "string", "enum": [*ORDER_TYPES, ""]},
    },
    "required": list(QUESTIONS),
    "additionalProperties": False,
}

Answers = dict[str, str]


def _norm(text: str) -> str:
    return " ".join(western_digits(text).casefold().split())


# How to recognise each question. The assistant uses its own words, in the buyer's language,
# and what we get may be a translation of that
_ASKED = {
    "opening": re.compile(r"\bai assistant\b|\bgood time\b|\bspeak (?:now|for)\b|असिस्टेंट"),
    "quantity": re.compile(r"\bquantity\b|\bhow (?:much|many)\b|मात्रा|कितन[ाीे]"),
    "city": re.compile(
        r"\b(?:which|what) (?:city|place|location)\b|\bwhere\b.*\bdeliver|"
        r"\bdeliver\w*\b.*\b(?:where|city|location)\b|किस शहर|कौन से शहर|कहां|कहाँ"
    ),
    "needed_by": re.compile(
        r"\bwhen\b.*\b(?:need|require|want|deliver)|\bby when\b|\bhow soon\b|कब तक|कब चाहिए"
    ),
    "budget": re.compile(r"\bbudget\b|\bprice range\b|बजट"),
    "order_type": re.compile(
        r"\bone[- ]time\b|\bregular (?:supply|order|basis)|एक बार|नियमित|रेगुलर"
    ),
}
_CLOSING = re.compile(r"\b(?:will|shall) (?:call|contact) you\b|कॉल करेंगे")
_WHEN = {
    "this_week": re.compile(
        r"\bthis week\b|\btoday\b|\btomorrow\b|\burgent(?:ly)?\b|\bimmediate(?:ly)?\b|"
        r"\b(?:is|isi) hafte\b|इस हफ्ते|इसी हफ्ते|\b[1-7] (?:days?|din)\b"
    ),
    "this_month": re.compile(r"\bthis month\b|\b(?:is|isi) mahine\b|इस महीने|इसी महीने"),
    "later": re.compile(r"\blater\b|\bnext month\b|\bagle mahine\b|\bbaad mein\b|अगले महीने|बाद में"),
}
_ORDER = {
    "one_time": re.compile(r"\bone[ -]?time\b|\bonly once\b|\bek baar\b|एक बार"),
    "regular": re.compile(
        r"\bregular(?:ly)?\b|\bevery (?:week|month)\b|\bmonthly\b|\bweekly\b|"
        r"\bhar mahine\b|हर महीने|रेगुलर"
    ),
}
_NOT = re.compile(
    r"\b(?:not|no|never|don'?t|nahi|nahin|without)\b|नहीं|\b(?:no idea|depends|maybe|can'?t say)\b"
)
_STOP = re.compile(
    r"\b(?:do not|don'?t|never|stop) (?:call|calling|phone|phoning)\b"
    r"(?! (?:me )?(?:now|right now|today|at this))|"
    r"\bremove my (?:number|name)\b|\b(?:call|phone) mat kar\w*|(?:कॉल|फोन|फ़ोन) मत कर"
)


_NOT_INTERESTED = re.compile(
    r"\bnot interested\b|\bno (?:need|requirement)\b|\b(?:do not|don'?t) (?:need|want)\b|"
    r"\balready (?:bought|purchased|ordered)\b|\b(?:nahi|nahin) chahiye\b|नहीं चाहिए|ज़?रूरत नहीं"
)
_VOICEMAIL = re.compile(
    r"\bvoice ?mail\b|\bleave (?:a|your) message\b|\bafter the (?:tone|beep)\b|"
    r"\b(?:switched off|not reachable)\b"
)
FACTS = ("quantity", "city", "needed_by")


def buyer_text(turns: list[Turn]) -> str:
    return "\n".join(text for who, text in turns if who == "buyer")


def by_question(turns: list[Turn]) -> Answers:
    """What the buyer said after each question. A "hello?" before the first one is not an answer."""
    current, found = None, {}
    for who, text in turns:
        if who == "ai":
            text = _norm(text)
            # The last question counts: "500 kg, noted. Where should we deliver it?"
            asked = [
                (match.start(), name)
                for name, pattern in _ASKED.items()
                for match in pattern.finditer(text)
            ]
            # After a remark, such as "our executive will tell you the price", the question stands
            current = max(asked)[1] if asked else None if _CLOSING.search(text) else current
        elif current and text.strip():
            found[current] = f"{found.get(current, '')} {text.strip()}".strip()
    return found


def wants_no_calls(turns: list[Turn]) -> bool:
    return bool(_STOP.search(_norm(buyer_text(turns)).replace("’", "'")))


def outcome_of(turns: list[Turn], answers: Answers) -> str | None:
    """qualified | unclear | not_interested | no_calls, or None if the buyer said nothing."""
    text = _norm(buyer_text(turns)).replace("’", "'")
    if not text or _VOICEMAIL.search(text):
        return None
    if wants_no_calls(turns):
        return "no_calls"
    if any(name in answers for name in FACTS):
        return "qualified"
    if _NOT_INTERESTED.search(text):
        return "not_interested"
    # Two answers are a talk, even if we do not recognise the questions
    spoke = [text for who, text in turns if who == "buyer" and _norm(text)]
    talked = len(spoke) > 1 and any(who == "ai" for who, _ in turns)
    return "unclear" if by_question(turns) or talked else None


def _one_of(patterns: dict[str, re.Pattern], text: str) -> str | None:
    if _NOT.search(text):
        return None
    found = [name for name, pattern in patterns.items() if pattern.search(text)]
    return found[0] if len(found) == 1 else None


def by_rules(turns: list[Turn]) -> Answers:
    said = by_question(turns)
    places = places_in(said.get("city", ""))
    budget = " ".join(said.get("budget", "").split())
    found = {
        "quantity": find_quantity(said.get("quantity", "")),
        "city": places.pop().title() if len(places) == 1 else None,
        "needed_by": _one_of(_WHEN, _norm(said.get("needed_by", ""))),
        "budget": budget if numbers_in(budget) and len(budget) <= 60 else None,
        "order_type": _one_of(_ORDER, _norm(said.get("order_type", ""))),
    }
    if budget and redact(budget) != budget:
        found["budget"] = None
    return {name: value for name, value in found.items() if value}


def fill_gaps(answers: Answers, data: dict[str, Any], turns: list[Turn]) -> Answers:
    """What a model found, if the buyer really said it. Never replaces what the rules found."""
    text, said, more = _norm(buyer_text(turns)), by_question(turns), {}
    for name in ("quantity", "city", "budget"):
        value = data.get(name)
        value = " ".join(value.split()) if isinstance(value, str) else ""
        if not 0 < len(value) <= 60 or not re.search(
            rf"(?<!\w){re.escape(_norm(value))}(?!\w)", text
        ):
            continue
        if name != "city" and not (numbers_in(value) or number_words_in(value)):
            continue
        more[name] = value
    for name, known in (("needed_by", NEEDED_BY), ("order_type", ORDER_TYPES)):
        answer = _norm(said.get(name, ""))
        value = data.get(name)
        if isinstance(value, str) and value in known and answer and not _NOT.search(answer):
            more[name] = value
    return more | answers


def summary(answers: Answers) -> str:
    """Such as "500 kg, Surat, needed this week, regular orders"."""
    parts = [answers.get("quantity"), answers.get("city")]
    if "needed_by" in answers:
        parts.append(f"needed {NEEDED_BY[answers['needed_by']]}")
    if "order_type" in answers:
        parts.append(ORDER_TYPES[answers["order_type"]])
    if "budget" in answers:
        parts.append(f"budget: {answers['budget']}")
    return ", ".join(filter(None, parts))


def build_prompt(turns: list[Turn]) -> str:
    lines = [f"{who}: {redact(text)[:500]}" for who, text in turns]
    return PROMPT.replace("{transcript}", json.dumps("\n".join(lines)[:4000], ensure_ascii=False))
