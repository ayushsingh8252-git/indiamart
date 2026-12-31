"""Understands what a buyer says about an invoice.

Careful on purpose: "paid" adds to the money the seller sees as recovered, so anything unclear
is left to the seller. A model may help with the wording, but dates and amounts are read here.
"""

import calendar
import json
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any, NamedTuple

from app.services.scoring import redact, western_digits

SCHEMA = {
    "type": "object",
    "properties": {"intent": {"type": "string", "enum": ["paid", "promise", "dispute", "other"]}},
    "required": ["intent"],
    "additionalProperties": False,
}
PROMPT = (Path(__file__).parent.parent / "prompts" / "payment_reply.txt").read_text("utf-8")
MAX_DAYS_AHEAD = 90


class Reading(NamedTuple):
    intent: str  # paid | promise | dispute | other
    promised: date | None = None


OTHER = Reading("other")

_MONTHS = {
    name.lower(): i
    for names in (calendar.month_abbr, calendar.month_name)
    for i, name in enumerate(names)
    if name
} | {"sept": 9}
_DAYS = [
    ("mon", "monday", "सोमवार", "somvar"),
    ("tue", "tues", "tuesday", "मंगलवार", "mangalvar"),
    ("wed", "wednesday", "बुधवार", "budhvar"),
    ("thu", "thur", "thurs", "thursday", "गुरुवार", "guruvar"),
    ("fri", "friday", "शुक्रवार", "shukravar"),
    ("sat", "saturday", "शनिवार", "shanivar"),
    ("sun", "sunday", "रविवार", "ravivar"),
]
_WEEKDAY = {name: i for i, names in enumerate(_DAYS) for name in names}
_COUNT = {
    "a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "ten": 10, "ek": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5, "panch": 5, "das": 10,
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "दस": 10,
}  # fmt: skip


def _any(words) -> str:
    return "|".join(sorted(map(re.escape, words), key=len, reverse=True))


# \b does not work after Hindi vowel signs, so word ends are written out
_START, _END = r"(?<![\w\u0900-\u097f])", r"(?![\w\u0900-\u097f])"


def _word(pattern: str) -> re.Pattern:
    return re.compile(f"{_START}(?:{pattern}){_END}")


_N = rf"(?:\d{{1,2}}\s*(?:-|to|se)\s*)?(\d{{1,2}}|{_any(_COUNT)})"
_ORDINAL = r"(\d{1,2})(?:st|nd|rd|th)?"
_DATES = [
    # Before "dm", or "2-3 din" would be the 2nd of March
    ("days", _word(rf"{_N}\s*(?:days?|din|दिन|दिनों)")),
    ("weeks", _word(rf"{_N}\s*(?:weeks?|hafte|hafta|हफ्ते|हफ़्ते|हफ्ता)")),
    ("iso", _word(r"(20\d\d)-(\d{1,2})-(\d{1,2})")),
    ("dmy", _word(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})")),
    ("dm", _word(r"(\d{1,2})[/-](\d{1,2})")),
    ("day_month", _word(rf"{_ORDINAL}\s*(?:of\s+)?({_any(_MONTHS)})\.?(?:,?\s*(20\d\d))?")),
    ("month_day", _word(rf"({_any(_MONTHS)})\.?\s*{_ORDINAL}(?:,?\s*(20\d\d))?")),
    ("next_week", _word(r"(?:next|agle|अगले)\s+(?:week|hafte|हफ्ते|हफ़्ते)")),
    ("month_end", _word(
        r"month\s*end|end\s+of\s+(?:the\s+|this\s+)?month|(?:mahine|महीने)\s+(?:ke|के)\s+(?:end|ant|अंत)"
    )),
    ("plus2", _word(r"day\s+after\s+tomorrow|parso|परसों")),
    ("plus1", _word(r"tomorrow|tmrw|tomorow|kal|कल")),
    ("plus0", _word(r"today|aaj|आज|tonight")),
    ("month_day_only", _word(r"(\d{1,2})(?:st|nd|rd|th|\s*(?:tarikh|taarikh|तारीख))")),
    ("weekday", _word(f"(?:next\\s+|agle\\s+)?({_any(_WEEKDAY)})")),
]  # fmt: skip


def _make(year: int | None, month: int, day: int, today: date) -> date:
    if year is not None:
        return date(year + 2000 if year < 100 else year, month, day)
    found = date(today.year, month, day)
    return found if found >= today else date(today.year + 1, month, day)


def _date_of(kind: str, m: re.Match, today: date) -> date:
    def number(text: str) -> int:
        return _COUNT[text] if text in _COUNT else int(text)

    match kind:
        case "iso":
            return date(int(m[1]), int(m[2]), int(m[3]))
        case "dmy":
            return _make(int(m[3]), int(m[2]), int(m[1]), today)
        case "dm":
            return _make(None, int(m[2]), int(m[1]), today)
        case "day_month":
            return _make(int(m[3]) if m[3] else None, _MONTHS[m[2]], int(m[1]), today)
        case "month_day":
            return _make(int(m[3]) if m[3] else None, _MONTHS[m[1]], int(m[2]), today)
        case "days":
            return today + timedelta(days=number(m[1]))
        case "weeks":
            return today + timedelta(weeks=number(m[1]))
        case "next_week":
            return today + timedelta(weeks=1)
        case "month_end":
            return today.replace(day=calendar.monthrange(today.year, today.month)[1])
        case "month_day_only":
            day = int(m[1])
            if day >= today.day:
                return today.replace(day=day)
            after = today.replace(day=28) + timedelta(days=4)
            return after.replace(day=day)
        case "weekday":
            return today + timedelta(days=(_WEEKDAY[m[1]] - today.weekday() - 1) % 7 + 1)
    return today + timedelta(days=int(kind.removeprefix("plus")))


def split_dates(text: str, today: date) -> tuple[set[date], str]:
    """All days the text names, and the text without them."""
    found: set[date] = set()
    for kind, pattern in _DATES:
        for m in pattern.finditer(text):
            try:
                found.add(_date_of(kind, m, today))
            except ValueError:  # such as 31/2
                found.add(date.min)
        text = pattern.sub(" ", text)
    return found, text


def find_date(text: str, today: date) -> date | None:
    """The one day the buyer names. None if there is none, several, or it makes no sense."""
    found, _ = split_dates(clean(text), today)
    if len(found) != 1:
        return None
    day = found.pop()
    return day if today <= day <= today + timedelta(days=MAX_DAYS_AHEAD) else None


def clean(text: str) -> str:
    return " ".join(western_digits(text).casefold().split())


_DISPUTE = _word(
    r"dispute\w*|wrong|incorrect|mistake|damaged?|defective|broken|refund|returned|return\s+(?:it|the|your|material|goods)|complain\w*|"
    r"not\s+received\s+(?:the\s+)?(?:material|goods|order|delivery)|(?:poor|bad)\s+quality|"
    r"(?:material|goods|order|delivery|maal)\s+(?:is\s+|are\s+|has\s+been\s+)?not\s+(?:yet\s+)?received|"
    r"short\s+supply|galat|kharab|गलत|ग़लत|खराब|ख़राब"
)
# Any of these means that the money has not (all) arrived, or that we cannot be sure
_NOT_PAID = _word(
    r"not|no|nahi|nahin|nai|नहीं|never|yet|will|shall|would|can|could|going|soon|later|next|when|if|"
    r"after|before|tomorrow|kal|कल|cheque|check|cheq|चेक|half|part|partial\w*|partly|some|advance|"
    r"balance|remaining|rest|baki|baaki|बाकी|aadha|आधा|kare?nge|karunga|denge|dunga|करेंगे|करूंगा|"
    r"देंगे|दूंगा|do\s+din|dispute\w*|wrong|why|who|wait|unpaid|except|other|failed|pending"
)
_STRONG = _word(r"paid|transferred|remitted|credited")
_MONEY = _word(r"payment|payments|amount|money|paisa|paise|पेमेंट|भुगतान|पैसे|पैसा")
_DONE = _word(
    r"done|made|completed?|sent|cleared|successful|kar\s*(?:diya|di)|ho\s*(?:gaya|gayi|gya|chuka)|"
    r"bhej\s*(?:diya|di)|de\s*(?:diya|di)|कर\s*(?:दिया|दी)|हो\s*(?:गया|गयी|गई|चुका)|"
    r"भेज\s*(?:दिया|दी)|दे\s*(?:दिया|दिये|दिए)"
)
# May stand around "paid" without changing what it means
_FILLER = _word(
    r"hi|hello|dear|sir|madam|ji|जी|bhai|team|ok|okay|yes|haan|han|ha|हाँ|हां|i|we|have|has|had|been|"
    r"is|are|was|it|this|that|already|just|now|the|your|our|my|full|fully|complete|all|invoice|"
    r"bill|no|number|for|of|by|on|via|through|to|from|in|and|please|pls|kindly|check|confirm|"
    r"thanks|thank|you|upi|neft|imps|rtgs|gpay|google|phonepe|paytm|bank|online|account|utr|ref|"
    r"reference|txn|transaction|id|rs|inr|maine|humne|hamne|मैंने|हमने|ne|ने|ka|का|ki|की|today|"
    r"aaj|आज|yesterday|morning|evening|successfully|phone"
)
_WILL_PAY = _word(
    r"pay|paying|payment|transfer|clear|settle|deposit|cheque|bhej\w*|de\s*(?:denge|dunga|dege)|"
    r"kar\s*(?:denge|dunga|dege)|karenge|karunga|पेमेंट|भुगतान|कर\s*(?:देंगे|दूंगा)|करेंगे|दे\s*(?:देंगे|दूंगा)"
)
_AROUND_DATE = _word(
    r"ok|okay|yes|sir|madam|ji|जी|by|on|before|till|until|tak|तक|ko|को|sure|definitely|pakka|"
    r"will|do|it|i|we|within|in|please|the|haan|हाँ|हां"
)


def _without(text: str, number: str) -> str:
    number = clean(number)
    return text.replace(number, " ") if number else text


def odd_numbers(text: str, amount: int, number: str) -> bool:
    """Numbers that are not the full amount, the invoice number or a bank reference."""
    text = _without(text, number)
    for found in re.findall(r"\d[\d,]*(?:\.\d+)?", text):
        value = found.replace(",", "")
        if len(value) < 9 and (float(value) != amount):
            return True
    return False


def by_rules(text: str, today: date, amount: int, number: str) -> Reading:
    """Only what is clear without a model."""
    text = clean(text)
    if _DISPUTE.search(text):
        return Reading("dispute")
    if "?" in text:
        return OTHER
    rest = _without(text, number)
    if not odd_numbers(text, amount, number):
        said = _STRONG.search(rest) or (_MONEY.search(rest) and _DONE.search(rest))
        left = rest
        for pattern in (_STRONG, _MONEY, _DONE, _FILLER):
            left = pattern.sub(" ", left)
        left = re.sub(r"[\w-]*\d[\w-]*|[^\w\u0900-\u097f]", " ", left)
        if said and not left.strip():
            return Reading("paid")
    promised = find_date(rest, today)
    if promised and not _word(r"not|nahi|nahin|नहीं|paid|cannot|can't").search(rest):
        _, left = split_dates(rest, today)
        only_a_date = not re.sub(r"[^\w\u0900-\u097f]", "", _AROUND_DATE.sub(" ", left))
        if _WILL_PAY.search(rest) or only_a_date:
            return Reading("promise", promised)
    return OTHER


def check(data: dict[str, Any], text: str, today: date, amount: int, number: str) -> Reading:
    """What a model says counts only if the text does not speak against it."""
    text, intent = clean(text), data.get("intent")
    if intent == "dispute":
        return Reading("dispute")
    if intent == "paid":
        doubt = "?" in text or "%" in text or _NOT_PAID.search(text)
        if not doubt and not odd_numbers(text, amount, number):
            return Reading("paid")
    if intent == "promise":
        promised = find_date(_without(text, number), today)
        if promised:
            return Reading("promise", promised)
    return OTHER


def build_prompt(text: str) -> str:
    return PROMPT.replace("{message}", json.dumps(redact(text)[:1000], ensure_ascii=False))
