"""Makes one planned call to a silent lead.

Like sending a message: claim it (all rules run here, under locks), call, record the result.
A crash can lose a call but never repeats it: one attempt per lead (Section 1).
"""

import json
import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import DndSuppression, Event, Followup, Lead, Message, Seller
from app.services import guards
from app.services.call_answers import (
    SCHEMA,
    Answers,
    build_prompt,
    by_question,
    by_rules,
    fill_gaps,
    summary,
    wants_no_calls,
)
from app.services.lead_scoring import budget_left
from app.services.llm import Answer, Llm
from app.services.outbound import cancel_followups, lock_lead
from app.services.scoring import NO_QUANTITY
from app.services.voice import MAX_SECONDS, SCRIPT, CallResult, VoiceProvider

log = logging.getLogger("arq.worker")
SPEAKERS = {"ai": "AI", "buyer": "Buyer"}


class Called(NamedTuple):
    outcome: str  # answered | no_answer | busy | failed | skipped, or why there was no call
    tell: bool = False  # the seller should call back


def cost_of(provider: VoiceProvider, seconds: int) -> Decimal:
    return provider.rupees_per_minute * seconds / 60


async def make_call(
    sessionmaker: async_sessionmaker[AsyncSession],
    voice: VoiceProvider | None,
    llm: Llm,
    followup_id: UUID,
) -> Called:
    async with sessionmaker() as db:
        lead_id = await db.scalar(
            select(Followup.lead_id).where(
                Followup.id == followup_id, Followup.status == "scheduled"
            )
        )
        lead = await lock_lead(db, lead_id) if lead_id else None
        if lead is None:
            return Called("skipped")
        # Read again now that the lead is locked: a reply may just have cancelled it
        followup = await db.scalar(
            select(Followup)
            .where(
                Followup.id == followup_id,
                Followup.kind == guards.VOICE_CALL,
                Followup.status == "scheduled",
                Followup.due_at <= func.now(),
            )
            .with_for_update()
        )
        if followup is None:
            return Called("skipped")
        seller = await db.scalar(
            select(Seller).where(Seller.id == lead.seller_id).with_for_update(key_share=True)
        )
        ids = {"seller_id": seller.id, "lead_id": lead.id}
        most = cost_of(voice, MAX_SECONDS) if voice else Decimal(0)
        block = await guards.check_call(db, followup, lead, seller, voice is not None, most)
        if block:
            if block.retry_in:
                followup.due_at = func.now() + block.retry_in
            else:
                followup.status, followup.cancelled_reason = "cancelled", block.reason
                if block.reason == "voice_budget_hit":
                    db.add(Event(**ids, type="budget_hit", payload={"kind": "voice"}))
                db.add(Event(**ids, type="call_skipped", payload={"reason": block.reason}))
            await db.commit()
            return Called(block.reason)

        # The full two minutes are set aside now, so calls at the same time cannot overspend
        month = guards.this_month()
        await guards.add_usage(db, seller.id, "voice", month, MAX_SECONDS, most)
        followup.status, followup.sent_at = "sending", func.now()
        db.add(Event(**ids, type="call_placed", payload={"script": SCRIPT}))
        phone = lead.buyer_phone
        metadata = {"seller": seller.company_name, "product": lead.product_asked}
        started = datetime.now(UTC)
        await db.commit()

    try:
        result = await voice.place_call(phone, SCRIPT, metadata)
    except Exception as exc:  # whatever happened, there is no second attempt
        log.error("Call for lead %s failed: %s", ids["lead_id"], type(exc).__name__)
        result = CallResult("failed")
    turns = list(result.transcript)
    said = by_question(turns)
    stop = wants_no_calls(turns)
    answers = by_rules(turns)

    async with sessionmaker() as db:
        lead = await lock_lead(db, ids["lead_id"])
        if lead is None:  # deleted meanwhile
            return Called("skipped")
        cost = cost_of(voice, result.seconds)
        unused = result.seconds - MAX_SECONDS
        await guards.add_usage(db, ids["seller_id"], "voice", month, unused, cost - most)
        followup = await db.get(Followup, followup_id)
        failed = result.outcome == "failed"
        followup.status = "failed" if failed else "sent"
        followup.cancelled_reason = "call_failed" if failed else None
        message = Message(
            **ids,
            direction="out",
            channel="voice",
            body=json.dumps(answers, ensure_ascii=False) if answers else None,
            call_duration_seconds=result.seconds,
            call_outcome=result.outcome,
            call_transcript="\n".join(f"{SPEAKERS[who]}: {text}" for who, text in turns) or None,
            sent_at=started,
        )
        db.add(message)
        if stop:
            await db.execute(
                insert(DndSuppression)
                .values(phone=phone, seller_id=ids["seller_id"], reason=guards.NO_CALLS)
                .on_conflict_do_nothing()
            )
        if said:  # the buyer has answered, so the automatic questions stop
            reason = "buyer_answered_call"
            await cancel_followups(db, [lead.id], reason, payments=False)
            if lead.status == "first_sent":
                lead.status = "replied" if stop else "qualified"
        payload = {"outcome": result.outcome, "seconds": result.seconds, "stop": stop}
        payload |= {"cost_rupees": str(round(cost, 2)), "tell": bool(said) and not stop}
        db.add(Event(**ids, type="call_ended", payload=payload))
        await db.commit()
        message_id = message.id

    if said:
        await save_answers(sessionmaker, llm, ids, message_id, turns, answers)
    return Called(result.outcome, payload["tell"])


async def save_answers(
    sessionmaker: async_sessionmaker[AsyncSession],
    llm: Llm,
    ids: dict[str, UUID],
    message_id: UUID,
    turns: list,
    answers: Answers,
) -> None:
    """Puts the answers on the lead. A model is only asked if the rules missed something."""
    asked: list[Answer] = []
    if llm.providers and set(answers) != set(SCHEMA["properties"]):
        async with sessionmaker() as db:
            seller = await db.get(Seller, ids["seller_id"])
            may_ask = seller is not None and await budget_left(db, seller)
        if may_ask:
            asked = await llm.ask(build_prompt(turns), SCHEMA)
    if asked and asked[-1].data is not None:
        answers = fill_gaps(answers, asked[-1].data, turns)
    async with sessionmaker() as db:
        lead = await lock_lead(db, ids["lead_id"])
        if lead is None:
            return
        if asked:
            cost = sum((a.cost_rupees for a in asked), Decimal(0))
            tokens = sum(a.tokens for a in asked)
            await guards.add_usage(db, ids["seller_id"], "llm", guards.this_month(), tokens, cost)
        if answers:
            message = await db.get(Message, message_id)
            message.body = json.dumps(answers, ensure_ascii=False)
            put_on_lead(lead, answers)
            payload = {"found": sorted(answers), "method": asked[-1].provider if asked else "rules"}
            db.add(Event(**ids, type="call_answers", payload=payload))
        await db.commit()


def put_on_lead(lead: Lead, answers: Answers) -> None:
    lead.quantity_text = lead.quantity_text or answers.get("quantity")
    lead.buyer_city = lead.buyer_city or answers.get("city")
    earlier = lead.score_reason or ""
    if "quantity" in answers:
        kept = (part.strip() for part in earlier.split(","))
        earlier = ", ".join(p for p in kept if p and p.casefold() != NO_QUANTITY)
    parts = [f"On the call: {summary(answers)}", earlier and f"Enquiry: {earlier}"]
    lead.score_reason = ". ".join(filter(None, parts))
