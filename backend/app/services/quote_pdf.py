"""Reads the total, the quote number and phone numbers from a quote PDF.

Never guesses: if the file shows two possible totals, there is no total.
PDFs come from outside, and a bad one can use endless time and memory. So the reading happens
in a separate process with limits and without our secrets: python -m app.services.quote_pdf FILE
"""

import asyncio
import calendar
import json
import re
import sys
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import NamedTuple

MAX_AMOUNT = 2_000_000_000
MAX_PAGES = 10
TIMEOUT_SECONDS = 10

_MONEY = re.compile(
    r"(?<![\d.,/-])(?P<sign>₹|rs\.?|inr)?\s*"
    r"(?P<whole>\d{1,3}(?:,\d{2,3})+|\d+)(?P<cents>\.\d{1,2})?(?![\d%,/-]*[\d%])",
    re.IGNORECASE,
)
# The surest label first
_LABELS = [
    re.compile(r"\b(?:grand\s+total|(?:net|total|amount)\s+(?:amount\s+)?payable)\b", re.I),
    re.compile(r"\b(?:total\s+(?:amount|value|price)|net\s+(?:amount|total))\b", re.I),
    re.compile(r"\btotal\b(?!\s*(?:qty|quantity|gst|tax|weight|disc))", re.I),
]
_NOT_THE_TOTAL = re.compile(r"\b(?:sub\s*-?\s*total|before\s+tax|taxable|in\s+words)\b", re.I)
# Like the sending rules, this also accepts the demo numbers, which start with 55501
_PHONE = re.compile(r"(?<!\d)(?=(?:\+?91[ -]?|0)?((?:[6-9]|55501)(?:[ -]?\d){5,9})(?!\d))")
_VALID = re.compile(
    r"\bvalid(?:ity)?(?:\s+(?:date|period))?\s*(?:is\s+)?"
    r"(?:till|until|untill|up\s*to|through|thru|date)?\s*[:.-]*\s*(?=[a-z]{0,9}\.?\s*\d)",
    re.IGNORECASE,
)
_MONTHS = {name.lower(): i for i, name in enumerate(calendar.month_abbr) if name}
_NUMBER = re.compile(
    r"\b(?:quotation|quote|qtn|estimate|proforma(?:\s+invoice)?)\s*(?:(?:no|number|ref)\b|#)"
    r"[ .:#-]*([A-Z0-9][A-Z0-9/_-]{0,30})",
    re.IGNORECASE,
)


class QuotePdf(NamedTuple):
    amount: int | None = None
    number: str | None = None
    phones: list[str] = []
    valid_until: str | None = None  # as 2027-01-15


def to_rupees(text: str) -> int | None:
    """ "₹59,000.50" becomes 59001. None if it is not one amount."""
    cleaned = re.sub(r"(?i)^(₹|rs\.?|inr)|/-$|[,\s]", "", text.strip())
    if not re.fullmatch(r"[0-9]{1,12}(\.[0-9]{1,2})?", cleaned):
        return None
    amount = int(Decimal(cleaned).quantize(Decimal(1), ROUND_HALF_UP))
    return amount if 0 < amount <= MAX_AMOUNT else None


def amounts_in(line: str) -> set[int]:
    """What looks like money. A plain number counts only if nothing else does."""
    money, plain = set(), set()
    for m in _MONEY.finditer(line):
        value = to_rupees(m["whole"] + (m["cents"] or ""))
        if value:
            (money if m["sign"] or "," in m["whole"] or m["cents"] else plain).add(value)
    return money or plain


def find_amount(text: str) -> int | None:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for label in _LABELS:
        found: set[int] = set()
        for i, line in enumerate(lines):
            match = label.search(line)
            if not match or _NOT_THE_TOTAL.search(line):
                continue
            after = amounts_in(line[match.end() :])
            if not after and i + 1 < len(lines) and not re.search(r"[^\W\d_]{4,}", lines[i + 1]):
                after = amounts_in(lines[i + 1])  # the number is under the label
            found |= after
        if found:
            return found.pop() if len(found) == 1 else None
    return None


def find_number(text: str) -> str | None:
    found = {m[1] for m in _NUMBER.finditer(text) if re.search(r"\d", m[1])}
    return found.pop() if len(found) == 1 else None


def read_day(text: str) -> date | None:
    """Indian order: the day comes first when the month is a number."""
    if m := re.match(r"(\d{1,2})\s*[/.-]\s*(\d{1,2})\s*[/.-]\s*(\d{4}|\d{2})(?!\d)", text):
        day, month, year = map(int, m.groups())
    elif m := re.match(r"(\d{4})-(\d{2})-(\d{2})(?!\d)", text):
        year, month, day = map(int, m.groups())
    elif m := re.match(
        r"(\d{1,2})(?:st|nd|rd|th)?[ -]*([a-z]{3})[a-z]*\.?[ ,-]*(\d{4}|\d{2})(?!\d)", text, re.I
    ):
        day, month, year = int(m[1]), _MONTHS.get(m[2].lower(), 0), int(m[3])
    elif m := re.match(
        r"([a-z]{3})[a-z]*\.? *(\d{1,2})(?:st|nd|rd|th)?[ ,]+(\d{4})(?!\d)", text, re.I
    ):
        day, month, year = int(m[2]), _MONTHS.get(m[1].lower(), 0), int(m[3])
    else:
        return None
    try:
        return date(year + 2000 if year < 100 else year, month, day)
    except ValueError:
        return None


def find_validity(text: str) -> str | None:
    """Only a written date. "Valid for 15 days" does not say from when."""
    found = {read_day(text[m.end() :]) for m in _VALID.finditer(text)}
    day = found.pop() if len(found) == 1 else None
    return day.isoformat() if day else None


def find_phones(text: str) -> list[str]:
    digits = (re.sub(r"\D", "", m[1]) for m in _PHONE.finditer(text))
    return list(dict.fromkeys("+91" + d for d in digits if len(d) == 10))[:200]


def read_file(path: str) -> QuotePdf:
    from pypdf import PdfReader

    pages = PdfReader(path).pages[:MAX_PAGES]
    # "layout" keeps a label and its number on one line, but fails on some files
    texts = []
    for mode in ("layout", "plain"):
        try:
            texts.append("\n".join(p.extract_text(extraction_mode=mode) for p in pages))
        except Exception as exc:  # a broken file can fail in any way
            print(type(exc).__name__, file=sys.stderr)
    amounts = (find_amount(t) for t in texts)
    numbers = (find_number(t) for t in texts)
    dates = (find_validity(t) for t in texts)
    return QuotePdf(
        next((a for a in amounts if a), None),
        next((n for n in numbers if n), None),
        find_phones("\n".join(texts)),
        next((d for d in dates if d), None),
    )


_one_at_a_time = asyncio.Semaphore(1)


async def read_pdf(path: Path) -> QuotePdf:
    """Empty if the file is scanned, locked, damaged or takes too long."""
    async with _one_at_a_time:
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "app.services.quote_pdf", str(path),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, env={},
        )  # fmt: skip
        try:
            output, _ = await asyncio.wait_for(process.communicate(), TIMEOUT_SECONDS)
            return QuotePdf(**json.loads(output))
        except (TimeoutError, ValueError, TypeError):
            return QuotePdf()
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()


if __name__ == "__main__":
    import resource

    resource.setrlimit(resource.RLIMIT_DATA, (256 * 1024**2,) * 2)
    resource.setrlimit(resource.RLIMIT_CPU, (TIMEOUT_SECONDS,) * 2)
    print(json.dumps(read_file(sys.argv[1])._asdict()))
