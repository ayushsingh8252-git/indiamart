"""Phones a buyer. Providers differ only in how they reach the phone network.

The time limits live in `WatchedVoice`, so that a provider built on it cannot skip
them. Sarvam (services/sarvam.py) runs its calls itself and reports the result.
"""

import asyncio
import logging
import math
import re
from abc import ABC, abstractmethod
from datetime import datetime
from decimal import Decimal
from typing import Any, NamedTuple

from app.config import Settings
from app.services.templates import one_line

log = logging.getLogger("arq.worker")
MAX_SECONDS = 120  # Section 1: hard cap
WRAP_UP_AT = 110  # when the assistant should start its last line
RING_SECONDS = 45
LONGEST_REPORT = 3600  # no provider lets a call last longer

SCRIPT = "qualify_v1"
# The assistant says these and nothing else: no prices, no negotiation
OPENING = (
    "Hello. This call is handled by an AI assistant, on behalf of {seller}. "
    "Is this a good time for 30 seconds?"
)
QUESTIONS = {
    "quantity": "You enquired about {product} on IndiaMART. What quantity do you need?",
    "city": "Which city should this be delivered to?",
    "needed_by": "When do you need it by: this week, this month, or later?",
    "budget": "Do you have a budget range in mind?",
    "order_type": "Is this a one-time order or regular supply?",
}
CLOSING = "Thank you. Our sales executive will call you shortly."
# The only answer to "what is the price?"
NO_PRICE = "Our sales executive will share the price with you. I am only noting your requirement."
SCRIPTS = {SCRIPT: (OPENING, *QUESTIONS.values(), CLOSING)}
_PRICE = re.compile(r"₹|\b(?:rs|inr|rupees?|price|rate)\b", re.IGNORECASE)

_DND = re.compile(r"\bNDNC\b|\bDND\b|do not disturb", re.IGNORECASE)

Turn = tuple[str, str]  # "ai" or "buyer", and what they said


class CallResult(NamedTuple):
    outcome: str  # answered | no_answer | busy | failed
    seconds: int = 0
    transcript: tuple[Turn, ...] = ()
    found: dict[str, Any] | None = None  # what the provider's own model made of it
    call_id: str | None = None  # the provider's
    dnd: bool = False  # the number is on the national Do Not Disturb register
    refused: bool = False  # the provider rejected the request itself: every call would fail


class Dialing(NamedTuple):
    """The call is on its way, and the result comes to /webhooks/voice."""

    call_id: str | None = None


Report = dict[str, Any]  # what a provider sends to our webhook after a call


class VoiceError(Exception):
    """The provider could not do what we asked."""


def storable(text: Any) -> str:
    """PostgreSQL refuses some characters that JSON allows."""
    return str(text).replace("\x00", "").encode("utf-8", "replace").decode()


def script_values(metadata: dict[str, Any]) -> dict[str, str]:
    """The seller and the product, as they may be said aloud."""
    values = {}
    for name, fallback in (("seller", "an IndiaMART seller"), ("product", "a product")):
        value = one_line(metadata.get(name), fallback)
        values[name] = fallback if name == "product" and _PRICE.search(value) else value
    return values


def script_lines(script_id: str, metadata: dict[str, Any]) -> list[str]:
    values = script_values(metadata)
    # One pass, so that a name containing "{product}" stays as it is
    return [re.sub(r"\{(\w+)\}", lambda m: values[m[1]], line) for line in SCRIPTS[script_id]]


class VoiceProvider(ABC):
    name: str = "test"

    @abstractmethod
    def cost(self, seconds: int) -> Decimal: ...

    @abstractmethod
    async def place_call(
        self, to_phone: str, script_id: str, metadata: dict[str, Any]
    ) -> CallResult | Dialing: ...

    async def look_up(self, call_id: str, started_at: datetime) -> CallResult | None:
        """The result of a call whose report got lost. None if it is not known (yet)."""
        return None

    async def close(self) -> None:  # noqa: B027  most have nothing to close
        pass

    def read_report(self, report: Report) -> CallResult:
        """Reads what came to the webhook, in Sarvam's format. VoiceError if it makes no sense.

        https://docs.sarvam.ai/api-reference/instant-outbound/webhook-payload
        """
        status = "answered" if report.get("status") == "connected" else report.get("status")
        if status not in ("answered", "no_answer", "busy", "failed"):
            raise VoiceError("unknown status")
        try:
            seconds = math.ceil(float(report.get("duration") or 0))
            turns = tuple(
                ("buyer" if turn["role"] == "user" else "ai", storable(turn["en_text"]))
                for turn in report.get("interaction_transcript") or ()
            )
        except (TypeError, ValueError, KeyError, OverflowError):
            raise VoiceError("unreadable report") from None
        found, call_id = report.get("final_agent_variables"), report.get("attempt_id")
        return CallResult(
            status,
            min(max(seconds, 0), LONGEST_REPORT) if status == "answered" else 0,
            turns,
            found if isinstance(found, dict) else None,
            storable(call_id) if call_id else None,
            dnd=status == "failed" and bool(_DND.search(str(report.get("failure_reason")))),
        )


class WatchedVoice(VoiceProvider):
    """For providers that let us follow the call and hang up."""

    rupees_per_minute: Decimal

    def cost(self, seconds: int) -> Decimal:
        return self.rupees_per_minute * seconds / 60

    async def place_call(
        self, to_phone: str, script_id: str, metadata: dict[str, Any]
    ) -> CallResult | Dialing:
        """Returns when the call is over, at the latest MAX_SECONDS after the buyer picked up."""
        clock = asyncio.get_running_loop().time
        try:
            call = await self.start(to_phone, script_lines(script_id, metadata))
        except VoiceError as exc:
            log.warning("Call could not start: %s", exc)
            return CallResult("failed")
        over = False
        try:
            try:
                async with asyncio.timeout(RING_SECONDS):
                    outcome = await self.wait_for_answer(call)
            except TimeoutError:
                return CallResult("no_answer")
            except VoiceError as exc:
                log.warning("Call failed while ringing: %s", exc)
                return CallResult("failed")
            if outcome != "answered":
                over = True
                return CallResult(outcome)
            answered_at = clock()
            try:
                async with asyncio.timeout(MAX_SECONDS):
                    seconds = await self.wait_for_end(call)
                over = True
            except TimeoutError:
                seconds = MAX_SECONDS
            except VoiceError as exc:
                log.warning("Lost sight of a call: %s", exc)
                seconds = clock() - answered_at
        finally:
            if not over:
                await self._hang_up_safely(call)
        try:
            transcript = tuple(await self.get_transcript(call))
        except VoiceError as exc:
            log.warning("No transcript: %s", exc)
            transcript = ()
        return CallResult("answered", min(math.ceil(seconds), MAX_SECONDS), transcript)

    async def _hang_up_safely(self, call: Any) -> None:
        for _ in range(3):
            try:
                return await self.hang_up(call)
            except VoiceError as exc:
                log.error("Could not hang up: %s", exc)

    @abstractmethod
    async def start(self, to_phone: str, lines: list[str]) -> Any:
        """Dials. Also tell the provider to stop by itself after MAX_SECONDS, and to begin the
        last line at WRAP_UP_AT. Returns whatever identifies the call."""

    @abstractmethod
    async def wait_for_answer(self, call: Any) -> str:
        """answered | no_answer | busy | failed"""

    @abstractmethod
    async def wait_for_end(self, call: Any) -> float:
        """Seconds the provider bills."""

    @abstractmethod
    async def hang_up(self, call: Any) -> None: ...

    @abstractmethod
    async def get_transcript(self, call: Any) -> list[Turn]: ...


class MockVoice(WatchedVoice):
    """Dials nobody. Numbers ending in 9 do not answer, and those ending in 8 are busy."""

    name = "mock"
    rupees_per_minute = Decimal("3.50")
    ANSWERS = (
        "Yes, tell me",
        "We need 500 kg",
        "Surat",
        "This week if possible",
        "Around 25,000 rupees",
        "Regular, every month",
    )

    async def start(self, to_phone: str, lines: list[str]) -> dict:
        return {"to": to_phone, "lines": lines}

    async def wait_for_answer(self, call: dict) -> str:
        return {"9": "no_answer", "8": "busy"}.get(call["to"][-1], "answered")

    async def wait_for_end(self, call: dict) -> float:
        return 74

    async def hang_up(self, call: dict) -> None:
        pass

    async def get_transcript(self, call: dict) -> list[Turn]:
        *asked, closing = call["lines"]
        turns: list[Turn] = []
        for line, answer in zip(asked, self.ANSWERS, strict=True):
            turns += [("ai", line), ("buyer", answer)]
        return [*turns, ("ai", closing)]


def make_voice(settings: Settings) -> VoiceProvider | None:
    if settings.voice_backend == "sarvam":
        from app.services.sarvam import SarvamVoice  # it is built on this module

        return SarvamVoice(settings)
    return MockVoice() if settings.voice_backend == "mock" else None
