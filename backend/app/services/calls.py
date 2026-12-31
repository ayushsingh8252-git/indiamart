"""Makes one planned call to a silent lead.

Like sending a message: claim it (all rules run here, under locks), call, record the result.
A crash can lose a call but never repeats it: one attempt per lead (Section 1).
"""

import hashlib
import hmac
import logging
from datetime import timedelta
from decimal import Decimal
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import get_settings
from app.models import Call, DndSuppression, Event, Followup, Lead, Seller, SellerSettings
from app.services import guards
from app.services.call_answers import (
    FACTS,
    SCHEMA,
    Answers,
    build_prompt,
    by_rules,
    fill_gaps,
    outcome_of,
    summary,
)
from app.services.call_lock import broken_rule, may_call, stop_calls, stopped_because
from app.services.lead_scoring import budget_left
from app.services.llm import Answer, Llm
from app.services.outbound import cancel_followups, lock_lead
from app.services.scoring import NO_QUANTITY
from app.services.voice import (
    MAX_SECONDS,
    SCRIPT,
    CallResult,
    Dialing,
    Turn,
    VoiceError,
    VoiceProvider,
)

log = logging.getLogger("arq.worker")
CALL_BACK = ("qualified", "unclear")  # the seller should phone these buyers
REPORT_LATE_AFTER = timedelta(minutes=4)
LOST_AFTER = timedelta(minutes=10)  # longer than any call
ON_THE_CALL, ON_A_TEST = "On the call: ", "On a test call: "


class Called(NamedTuple):
    outcome: str  # a call status, "skipped", or why there was no call
    call_id: UUID | None = None  # set if the buyer said something
    stopped: bool = False  # this call broke a rule, so no more calls go out


def report_token(secret: str, call_id: UUID) -> str:
    """Part of the address a provider reports to, so that nobody else can report on a call."""
    return hmac.new(secret.encode(), f"voice:{call_id}".encode(), hashlib.sha256).hexdigest()


async def switch_calls(db: AsyncSession, seller_id: UUID, on: bool, by: str) -> None:
    settings = insert(SellerSettings).values(seller_id=seller_id, voice_enabled=on)
    await db.execute(
        settings.on_conflict_do_update(index_elements=["seller_id"], set_={"voice_enabled": on})
    )
    if not on:
        await db.execute(
            update(Followup)
            .where(
                Followup.seller_id == seller_id,
                Followup.kind == guards.VOICE_CALL,
                Followup.status == "scheduled",
            )
            .values(status="cancelled", cancelled_reason="voice_off")
        )
    db.add(Event(seller_id=seller_id, type="voice_access", payload={"on": on, "by": by}))


async def make_call(
    sessionmaker: async_sessionmaker[AsyncSession],
    voice: VoiceProvider | None,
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
        most = voice.cost(MAX_SECONDS) if voice else Decimal(0)
        settings = get_settings()
        available = voice is not None and may_call(settings, lead.buyer_phone)
        block = await guards.check_call(db, followup, lead, seller, available, most)
        if block is None and await stopped_because(db):
            block = guards.Block("calls_stopped", timedelta(hours=1))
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
        await guards.add_usage(db, seller.id, "voice", guards.this_month(), MAX_SECONDS, most)
        followup.status, followup.sent_at = "sending", func.now()
        call = Call(**ids, followup_id=followup.id, provider=voice.name, cost_rupees=most)
        db.add(call)
        await db.flush()
        call_id, phone = call.id, lead.buyer_phone
        payload = {"script": SCRIPT, "call_id": str(call_id), "provider": voice.name}
        db.add(Event(**ids, type="call_placed", payload=payload))
        token = report_token(settings.jwt_secret, call_id)
        address = f"{settings.public_base_url.rstrip('/')}/webhooks/voice/{call_id}/{token}"
        metadata = {"seller": seller.company_name, "product": lead.product_asked}
        metadata |= {"state": lead.buyer_state, "report_url": address}
        await db.commit()

    try:
        result = await voice.place_call(phone, SCRIPT, metadata)
    except Exception as exc:  # whatever happened, there is no second attempt
        log.error("Call for lead %s failed: %s", ids["lead_id"], type(exc).__name__)
        result = CallResult("failed")
    if isinstance(result, Dialing):
        if result.call_id:
            async with sessionmaker() as db:
                await db.execute(
                    update(Call).where(Call.id == call_id).values(provider_call_id=result.call_id)
                )
                await db.commit()
        return Called("dialing")
    return await finish_call(sessionmaker, voice, call_id, result) or Called("skipped")


async def finish_call(
    sessionmaker: async_sessionmaker[AsyncSession],
    voice: VoiceProvider,
    call_id: UUID,
    result: CallResult,
) -> Called | None:
    """Records how a call ended. None if that is known already: a result counts once."""
    broken = broken_rule(result)
    seconds = result.seconds
    turns = list(result.transcript)
    answers = fill_gaps(by_rules(turns), result.found or {}, turns)
    outcome = outcome_of(turns, answers)
    async with sessionmaker() as db:
        lead_id = await db.scalar(select(Call.lead_id).where(Call.id == call_id))
        lead = await lock_lead(db, lead_id) if lead_id else None
        if lead is None:  # deleted meanwhile
            return None
        call = await db.get(Call, call_id)
        # A call that was given up as lost keeps its cost, and its result may still come
        lost = call.status == "failed" and call.cost_rupees > 0
        if call.status != "dialing" and not lost:
            if not result.call_id or call.provider_call_id in (None, result.call_id):
                return None
            stopped = await stop_calls(db, "called_twice", call_id)
            await db.commit()
            return Called(call.status, stopped=stopped)
        call.provider_call_id = call.provider_call_id or result.call_id
        ids = {"seller_id": lead.seller_id, "lead_id": lead.id}
        cost = voice.cost(seconds)
        month = call.started_at.astimezone(guards.IST).date().replace(day=1)
        unused = seconds - MAX_SECONDS
        await guards.add_usage(db, lead.seller_id, "voice", month, unused, cost - call.cost_rupees)
        call.status = result.outcome
        if result.outcome == "answered":
            call.status = "capped" if seconds >= MAX_SECONDS else "completed"
        call.outcome, call.seconds, call.cost_rupees = outcome, seconds, cost
        call.answers, call.turns = answers, [list(turn) for turn in turns]
        followup = await db.get(Followup, call.followup_id) if call.followup_id else None
        if followup:
            failed = call.status == "failed"
            followup.status = "failed" if failed else "sent"
            followup.cancelled_reason = "call_failed" if failed else None
        if outcome == "no_calls" or result.dnd:
            listed = {"seller_id": None, "reason": "dnd_registry"}  # the register is for everyone
            if not result.dnd:
                listed = {"seller_id": lead.seller_id, "reason": guards.NO_CALLS}
            await db.execute(
                insert(DndSuppression)
                .values(phone=lead.buyer_phone, **listed)
                .on_conflict_do_nothing()
            )
        if outcome:  # the buyer has answered, so the automatic questions stop
            await cancel_followups(db, [lead.id], "buyer_answered_call", payments=False)
        if outcome == "qualified" and lead.status == "first_sent":
            lead.status = "qualified"
        payload = {"call_id": str(call_id), "status": call.status, "outcome": outcome}
        payload |= {"seconds": seconds, "cost_rupees": str(round(cost, 2))}
        payload["tell"] = outcome in CALL_BACK
        db.add(Event(**ids, type="call_ended", payload=payload))
        status = call.status
        stopped = bool(broken) and await stop_calls(db, broken, call_id)
        await db.commit()
    return Called(status, call_id if outcome else None, stopped)


async def read_answers(
    sessionmaker: async_sessionmaker[AsyncSession], llm: Llm, call_id: UUID
) -> UUID | None:
    """Puts the answers on the lead. A model is only asked if the rules missed something.

    Returns the lead if the seller should phone the buyer.
    """
    async with sessionmaker() as db:
        call = await db.get(Call, call_id)
        if call is None or call.outcome is None:
            return None
        turns: list[Turn] = [(who, text) for who, text in call.turns]
        answers: Answers = call.answers
        may_ask = llm.providers and set(answers) != set(SCHEMA["properties"])
        may_ask = may_ask and await budget_left(db, await db.get(Seller, call.seller_id))
    asked: list[Answer] = await llm.ask(build_prompt(turns), SCHEMA) if may_ask else []
    if asked and asked[-1].data is not None:
        answers = fill_gaps(answers, asked[-1].data, turns)
    async with sessionmaker() as db:
        lead = await lock_lead(db, call.lead_id)
        if lead is None:
            return None
        call = await db.get(Call, call_id)
        ids = {"seller_id": call.seller_id, "lead_id": call.lead_id}
        if asked:
            cost = sum((a.cost_rupees for a in asked), Decimal(0))
            tokens = sum(a.tokens for a in asked)
            await guards.add_usage(db, call.seller_id, "llm", guards.this_month(), tokens, cost)
        if answers:
            call.answers = answers
            put_on_lead(lead, answers, call.simulated)
            if call.outcome == "unclear" and any(name in answers for name in FACTS):
                call.outcome = "qualified"
                if lead.status == "first_sent":
                    lead.status = "qualified"
            payload = {"found": sorted(answers), "method": asked[-1].provider if asked else "rules"}
            db.add(Event(**ids, type="call_answers", payload=payload))
        lead_id, outcome = call.lead_id, call.outcome
        await db.commit()
    return lead_id if outcome in CALL_BACK else None


def put_on_lead(lead: Lead, answers: Answers, simulated: bool) -> None:
    lead.quantity_text = lead.quantity_text or answers.get("quantity")
    lead.buyer_city = lead.buyer_city or answers.get("city")
    earlier = lead.score_reason or ""
    if earlier.startswith((ON_THE_CALL, ON_A_TEST)):  # the job ran twice
        return
    if "quantity" in answers:
        kept = (part.strip() for part in earlier.split(","))
        earlier = ", ".join(p for p in kept if p and p.casefold() != NO_QUANTITY)
    source = ON_A_TEST if simulated else ON_THE_CALL
    parts = [source + summary(answers), earlier and f"Enquiry: {earlier}"]
    lead.score_reason = ". ".join(filter(None, parts))


async def recover_calls(
    sessionmaker: async_sessionmaker[AsyncSession], voice: VoiceProvider
) -> list[Called]:
    """Asks the provider about calls that should be over but were never reported."""
    async with sessionmaker() as db:
        late = await db.execute(
            select(Call.id, Call.provider_call_id, Call.started_at).where(
                Call.status == "dialing",
                Call.provider == voice.name,
                Call.provider_call_id.is_not(None),
                Call.started_at < func.now() - REPORT_LATE_AFTER,
            )
        )
        late = late.all()
    done = []
    for call_id, provider_call_id, started_at in late:
        try:
            result = await voice.look_up(provider_call_id, started_at)
        except VoiceError as exc:
            log.warning("Could not look up call %s: %s", call_id, exc)
            continue
        if result:
            done.append(await finish_call(sessionmaker, voice, call_id, result))
    return [called for called in done if called]


async def close_lost_calls(db: AsyncSession) -> None:
    """The worker stopped during a call. The money stays counted: the call may have happened."""
    lost = await db.execute(
        update(Call)
        .where(Call.status == "dialing", Call.started_at < func.now() - LOST_AFTER)
        .values(status="failed")
        .returning(Call.id, Call.seller_id, Call.lead_id)
    )
    for call_id, seller_id, lead_id in lost:
        payload = {"call_id": str(call_id), "status": "failed", "outcome": None, "tell": False}
        payload["reason"] = "lost"
        db.add(Event(seller_id=seller_id, lead_id=lead_id, type="call_ended", payload=payload))
