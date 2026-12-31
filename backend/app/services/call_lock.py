"""Who may be phoned at all, and the emergency stop for every AI call.

The stop is kept in `events`, so it survives a restart and shows who did what.
"""

import re
from itertools import takewhile
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models import Event
from app.services.call_answers import buyer_text
from app.services.scoring import number_words_in, numbers_in
from app.services.voice import MAX_SECONDS, CallResult

_AI = re.compile(r"\bAI\b|\bA\.I\.|artificial intelligence|एआई", re.IGNORECASE)
_RUPEES = re.compile(
    r"(?:₹|\brs\.?|\binr)\s*(\d[\d,.]*)|(\d[\d,.]*)\s*(?:rupees?|rs\b|₹|/-|per (?:kg|piece|litre))",
    re.IGNORECASE,
)
REASONS = {
    "too_long": "A call lasted longer than two minutes.",
    "no_ai_notice": "The assistant did not say at the start that it is an AI.",
    "named_a_price": "The assistant named a price.",
    "called_twice": "A buyer was called more than once.",
    "refused": "The phone provider refused the call. Check the key, the IDs and the credit.",
    "owner": "You stopped the calls yourself.",
}


def open_to_buyers(settings: Settings) -> bool:
    """Real calls need the date on which they were declared to the phone operator."""
    if settings.voice_backend == "sarvam":
        return settings.voice_declared_on is not None
    return settings.voice_backend == "mock"


def may_call(settings: Settings, phone: str | None) -> bool:
    if settings.voice_backend == "sarvam" and (phone or "").startswith("+9155501"):
        return False  # sample leads
    return open_to_buyers(settings) or (
        settings.voice_backend == "sarvam" and phone in settings.test_numbers
    )


def broken_rule(result: CallResult) -> str | None:
    """Section 1, checked on what really happened in a call."""
    if result.refused:
        return "refused"
    if result.seconds > MAX_SECONDS + 1:  # providers do not measure to the exact second
        return "too_long"
    turns = result.transcript
    said_by_ai = [text for who, text in turns if who == "ai"]
    first = next((i for i, (who, _) in enumerate(turns) if who == "ai"), 0)
    opening = " ".join(text for _, text in takewhile(lambda turn: turn[0] == "ai", turns[first:]))
    if said_by_ai and not _AI.search(opening):
        return "no_ai_notice"
    known, spelt = numbers_in(buyer_text(list(turns))), number_words_in(buyer_text(list(turns)))
    for text in said_by_ai:
        amounts = {n for match in _RUPEES.findall(text) for n in numbers_in(" ".join(match))}
        # Repeating the buyer's own budget is fine, also if it was "twenty-five thousand"
        if any(not (spelt and float(n) >= 100) for n in amounts - known if n.isascii()):
            return "named_a_price"
    return None


async def stopped_because(db: AsyncSession) -> str | None:
    last = await db.scalar(
        select(Event)
        .where(Event.seller_id.is_(None), Event.type.in_(("calls_stopped", "calls_resumed")))
        .order_by(Event.id.desc())
        .limit(1)
    )
    return last.payload["reason"] if last and last.type == "calls_stopped" else None


async def stop_calls(db: AsyncSession, reason: str, call_id: UUID | None = None) -> bool:
    """For every seller, until the owner runs `app.calls_lock resume`. False if stopped already."""
    if await stopped_because(db):
        return False
    db.add(
        Event(type="calls_stopped", payload={"reason": reason, "call_id": call_id and str(call_id)})
    )
    return True
