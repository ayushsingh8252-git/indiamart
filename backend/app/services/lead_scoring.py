"""Scores one saved lead, then schedules its first reply."""

from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Event, Followup, Lead, Seller, UsageMonthly
from app.services import scoring
from app.services.guards import add_usage, this_month
from app.services.llm import Answer, Llm
from app.services.outbound import lock_lead

CATALOGUE_VIEW = "BIZ"
REPEAT_WITHIN = timedelta(days=90)


async def is_repeat_buyer(db: AsyncSession, lead: Lead) -> bool:
    if lead.buyer_phone is None:
        return False
    earlier = select(Lead.id).where(
        Lead.seller_id == lead.seller_id,
        Lead.buyer_phone == lead.buyer_phone,
        Lead.id != lead.id,
        Lead.created_at < lead.created_at,
        Lead.created_at > lead.created_at - REPEAT_WITHIN,
    )
    return bool(await db.scalar(select(earlier.exists())))


async def budget_left(db: AsyncSession, seller: Seller) -> bool:
    """Logs budget_hit once a month, not once per lead."""
    month = this_month()
    spent = await db.scalar(
        select(UsageMonthly.cost_rupees).where(
            UsageMonthly.seller_id == seller.id,
            UsageMonthly.month == month,
            UsageMonthly.kind == "llm",
        )
    )
    if (spent or 0) < seller.llm_budget_rupees:
        return True
    logged = select(Event.id).where(
        Event.seller_id == seller.id,
        Event.type == "budget_hit",
        Event.payload["kind"].astext == "llm",
        func.date_trunc("month", func.timezone("Asia/Kolkata", Event.created_at)) == month,
    )
    if not await db.scalar(select(logged.exists())):
        db.add(Event(seller_id=seller.id, type="budget_hit", payload={"kind": "llm"}))
        await db.commit()
    return False


async def score_lead(
    sessionmaker: async_sessionmaker[AsyncSession], llm: Llm, lead_id: UUID
) -> UUID | None:
    """Returns the first reply to send now, if any. Safe to run twice."""
    async with sessionmaker() as db:
        lead = await db.get(Lead, lead_id)
        if lead is None or lead.score is not None:
            return None
        seller = await db.get(Seller, lead.seller_id)
        enquiry = scoring.Enquiry(
            text=scoring.redact(lead.requirement_text or ""),
            product=scoring.redact(lead.product_asked or ""),
            city=scoring.redact(lead.buyer_city or ""),
            state=lead.buyer_state,
            has_phone=lead.buyer_phone is not None,
            is_repeat=await is_repeat_buyer(db, lead),
            category=seller.category,
            catalogue=seller.catalogue_text or "",
            delivery_states=seller.delivery_states,
            min_order_value=seller.min_order_value,
        )
        ask = bool(enquiry.text and llm.providers) and await budget_left(db, seller)

    # No database connection is held while waiting for a model
    answers: list[Answer] = []
    if ask:
        answers = await llm.ask(scoring.build_prompt(enquiry), scoring.SCHEMA)
    method = "rules"
    result = scoring.by_rules(enquiry)
    if answers and answers[-1].data is not None:
        method = answers[-1].provider
        result = scoring.check(answers[-1].data, enquiry)
    result = scoring.finish(result, enquiry)

    async with sessionmaker() as db:
        lead = await lock_lead(db, lead_id)
        if lead is None:
            return None
        if answers:  # paid for, even if another worker was faster
            cost = sum((a.cost_rupees for a in answers), Decimal(0))
            tokens = sum(a.tokens for a in answers)
            await add_usage(db, lead.seller_id, "llm", this_month(), tokens, cost)
        if lead.score is not None:
            await db.commit()
            return None
        lead.score, lead.tier, lead.score_reason = result.score, result.tier, result.reason
        lead.is_repeat = enquiry.is_repeat
        lead.quantity_text = result.quantity
        lead.buyer_city = lead.buyer_city or result.city
        if lead.status == "new":
            lead.status = "spam" if result.tier == "spam" else "scored"
        ids = {"seller_id": lead.seller_id, "lead_id": lead.id}
        payload = {"score": result.score, "tier": result.tier, "method": method}
        db.add(Event(**ids, type="scored", payload=payload | {"is_repeat": lead.is_repeat}))
        followup = await schedule_first_reply(db, lead, ids)
        await db.commit()
        return followup.id if followup else None


async def schedule_first_reply(db: AsyncSession, lead: Lead, ids: dict) -> Followup | None:
    existing = select(Followup.id).where(
        Followup.lead_id == lead.id, Followup.kind == "first_reply"
    )
    if lead.first_reply_at or await db.scalar(select(existing.exists())):
        return None
    # A catalogue view is not an enquiry, so "your enquiry" would be untrue
    skip = (
        "lead_spam"
        if lead.tier == "spam"
        else "catalogue_view"
        if lead.query_type == CATALOGUE_VIEW
        else None
    )
    if skip:
        db.add(Event(**ids, type="followup_skipped", payload={"reason": skip}))
        return None
    followup = Followup(**ids, kind="first_reply", due_at=func.now())
    db.add(followup)
    db.add(Event(**ids, type="followup_scheduled", payload={"kind": "first_reply"}))
    await db.flush()
    return followup
