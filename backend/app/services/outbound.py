"""Sends one scheduled message.

Three steps, so that a crash can lose a message but never send it twice:
claim it (guards run here, under locks), call WhatsApp, record the result.
"""

from datetime import timedelta
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import func, select, text, true
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Event, Followup, Lead, Message, Seller, WaTemplate
from app.services import guards
from app.services.catalogue import find_price
from app.services.templates import account_for, meta_name, render, template_values
from app.services.whatsapp import WhatsApp, WhatsAppError

TEMPLATE_FOR_KIND = {
    "first_reply": "first_reply",
    "chase_d1": "followup_1",
    "chase_d3": "followup_1",
    "chase_d7": "followup_2",
}
RETRY_IN = timedelta(minutes=5)
TOKEN_EXPIRED = 190
RETRY_AFTER_EXPIRY = timedelta(minutes=30)
RETRY_FOR = timedelta(hours=24)


async def lock_lead(db: AsyncSession, lead_id: UUID) -> Lead | None:
    """Sending and receiving both lock the lead first, so a reply and a send cannot overlap."""
    return await db.scalar(select(Lead).where(Lead.id == lead_id).with_for_update(key_share=True))


async def schedule_chases(db: AsyncSession, lead: Lead, first_reply: Followup) -> None:
    """Three reminders, unless the buyer answered while the first reply was going out."""
    answered = (
        select(Message.id)
        .join(Lead, Lead.id == Message.lead_id)
        .where(
            Lead.seller_id == lead.seller_id,
            Lead.buyer_phone == lead.buyer_phone,
            Message.direction == "in",
            Message.sent_at >= first_reply.sent_at,
        )
    )
    if lead.first_reply_at or await db.scalar(select(answered.exists())):
        return
    ids = {"seller_id": lead.seller_id, "lead_id": lead.id}
    for kind, delay in guards.CHASES.items():
        added = await db.scalar(
            insert(Followup)
            .values(**ids, kind=kind, due_at=func.now() + delay)
            .on_conflict_do_nothing(
                index_elements=["lead_id", "kind"], index_where=text("status = 'scheduled'")
            )
            .returning(Followup.id)
        )
        if added:
            db.add(Event(**ids, type="followup_scheduled", payload={"kind": kind}))


class Delivery(NamedTuple):
    outcome: str  # sent | failed | waiting | skipped, or the reason it was blocked
    expired_seller: UUID | None = None  # set if this seller's WhatsApp access has expired


async def deliver(
    sessionmaker: async_sessionmaker[AsyncSession],
    whatsapp: WhatsApp,
    followup_id: UUID,
    manual: bool = False,
) -> Delivery:
    """`manual` means the seller asked for it now, so it may go out before it is due."""
    async with sessionmaker() as db:
        lead_id = await db.scalar(
            select(Followup.lead_id).where(
                Followup.id == followup_id, Followup.status == "scheduled"
            )
        )
        lead = await lock_lead(db, lead_id) if lead_id else None
        if lead is None:
            return Delivery("skipped")
        # Read again now that the lead is locked: a reply may just have cancelled it
        followup = await db.scalar(
            select(Followup)
            .where(
                Followup.id == followup_id,
                Followup.status == "scheduled",
                true() if manual else Followup.due_at <= func.now(),
            )
            .with_for_update()
        )
        if followup is None:
            return Delivery("skipped")
        seller = await db.scalar(
            select(Seller).where(Seller.id == lead.seller_id).with_for_update(key_share=True)
        )
        name = TEMPLATE_FOR_KIND[followup.kind]
        template = await db.get(WaTemplate, (seller.id, name))
        values = template_values(lead, seller)
        price = find_price(seller.catalogue_text, lead.product_asked)
        if name == "first_reply" and price:
            with_price = await db.get(WaTemplate, (seller.id, "first_reply_price"))
            if with_price and with_price.status == "APPROVED":
                name, template = "first_reply_price", with_price
                values.append(price)
        account = account_for(seller)
        ids = {"seller_id": seller.id, "lead_id": lead.id}

        block = await guards.check_whatsapp(
            db, followup, lead, seller, template, connected=account is not None, manual=manual
        )
        if block:
            if manual:  # a refused click leaves the plan as it was
                return Delivery(block.reason)
            if block.retry_in:
                followup.due_at = func.now() + block.retry_in
            else:
                followup.status = "cancelled"
                followup.cancelled_reason = block.reason
                kind = "budget_hit" if block.reason == "budget_hit" else "followup_cancelled"
                payload = {"kind": followup.kind, "reason": block.reason}
                db.add(Event(**ids, type=kind, payload=payload))
            await db.commit()
            return Delivery(block.reason)

        month, cost = guards.this_month(), guards.price(template.category)
        await guards.add_usage(db, seller.id, "whatsapp", month, 1, cost)
        followup.status = "sending"
        followup.sent_at = func.now()
        phone, language, category = lead.buyer_phone, template.language, template.category
        await db.commit()

    error = message_id = None
    try:
        message_id = await whatsapp.send_template(account, phone, meta_name(name), language, values)
    except WhatsAppError as exc:
        error = exc

    async with sessionmaker() as db:
        lead = await lock_lead(db, lead.id)
        if lead is None:  # deleted meanwhile
            return Delivery("skipped")
        followup = await db.get(Followup, followup_id)
        if error:
            await guards.add_usage(db, seller.id, "whatsapp", month, -1, -cost)
            expired = error.code == TOKEN_EXPIRED
            may_retry = error.retry or expired  # wait for the seller to connect again
            if may_retry and guards.waited(followup) < RETRY_FOR and lead.first_reply_at is None:
                followup.status = "scheduled"
                followup.sent_at = None
                followup.due_at = func.now() + (RETRY_AFTER_EXPIRY if expired else RETRY_IN)
            else:
                followup.status = "failed"
                followup.cancelled_reason = f"meta_{error.code or 'no_answer'}"
                payload = {"kind": followup.kind, "code": error.code}
                db.add(Event(**ids, type="wa_failed", payload=payload))
        else:
            followup.status = "sent"
            db.add(
                Message(
                    **ids,
                    direction="out",
                    channel="whatsapp",
                    template_name=name,
                    body=render(name, values),
                    wa_message_id=message_id,
                )
            )
            lead.first_contacted_at = lead.first_contacted_at or func.now()
            if lead.status in ("new", "scored"):
                lead.status = "first_sent"
            payload = {"kind": followup.kind, "category": category}
            db.add(Event(**ids, type="wa_sent", payload=payload))
            if followup.kind == "first_reply":
                await schedule_chases(db, lead, followup)
        await db.commit()
        outcome = {"scheduled": "waiting"}.get(followup.status, followup.status)
    expired = error is not None and error.code == TOKEN_EXPIRED
    return Delivery(outcome, ids["seller_id"] if expired else None)
