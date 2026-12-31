"""Finds a price in the seller's own text. Copies it exactly; never calculates or guesses."""

import re

from app.services.templates import one_line

_AMOUNT = r"\d[\d,]*(?:\.\d+)?"
_CURRENCY = r"(?:₹|rs\.?|inr|रु\.?|रुपये)"
_PRICE = re.compile(
    rf"(?<!\w){_CURRENCY}\s*{_AMOUNT}(?:\s*/-)?"
    rf"(?:\s*(?:-|–|to|से)\s*{_CURRENCY}?\s*{_AMOUNT}(?:\s*/-)?)?"
    r"(?:\s*(?:/|per|प्रति)\s*[^\W\d_]+)?",
    re.IGNORECASE,
)
_FILLER = {"and", "for", "the", "with", "all", "type", "best", "quality", "new"}


def words_in(text: str) -> set[str]:
    words = re.findall(r"\w+", text.casefold())
    return {w.removesuffix("s") for w in words if len(w) > 1 and w not in _FILLER}


def find_price(catalogue: str | None, product: str | None) -> str | None:
    """Only if every word of the product is in one line and that line has one price."""
    wanted = words_in(product or "")
    if not wanted:
        return None
    prices = set()
    for line in re.split(r"[\n;]", catalogue or ""):
        found = _PRICE.findall(line)
        if not found:
            continue
        # Several products on one line: we cannot tell which price belongs to which
        if wanted <= words_in(_PRICE.sub(" ", line)):
            prices.update(found if len(found) == 1 else ["unclear", ""])
    if len(prices) != 1:
        return None
    price = prices.pop()
    return price if one_line(price, "") == price else None
