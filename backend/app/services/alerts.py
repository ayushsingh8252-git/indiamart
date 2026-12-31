"""Tells the seller, on their own phone, that something needs them now.

Sent from LeadLocker's WhatsApp number; by email if that is not possible.
"""

import json
import logging
from datetime import date, datetime, timedelta
from typing import NamedTuple
from uuid import UUID

from arq.connections import ArqRedis
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from app.email import EmailSender
from app.models import Event, Invoice, Lead, Message, Seller
from app.services.call_answers import summary
from app.services.guards import IST, add_usage, price, this_month
from app.services.templates import LANGUAGE, fill, indian_date, meta_name, one_line, rupees
from app.services.whatsapp import Account, WhatsApp, WhatsAppError

log = logging.getLogger("arq.worker")

DAILY_LIMIT = 10
KEPT_FOR_HOT = 3  # so that a busy morning of warm leads cannot use up a hot lead's alert
CLAIM_SECONDS = 60

# Approved once, for LeadLocker's own number. See app/setup_platform.py
_REPLY = (
    "lead replied: {{1}}, about {{2}}, from {{3}}. "
    "Call now: {{4}}. See this lead at {{5}} on LeadLocker."
)
SELLER_TEMPLATES = {
    "seller_hot_reply": f"🔥 HOT {_REPLY}",
    "seller_reply": f"A {_REPLY}",
    "seller_payment_paid": (
        "Payment update: {{1}} says invoice {{2}} for {{3}} is paid, "
        "so LeadLocker marked it as paid. "
        "Please check your bank. If the money has not arrived, press Undo at {{4}} on LeadLocker."
    ),
    "seller_payment_promise": (
        "Payment update: {{1}} promised to pay invoice {{2}} for {{3}} by {{5}}. "
        "The next reminder goes out after that day. See {{4}} on LeadLocker."
    ),
    "seller_payment_dispute": (
        "Payment problem: {{1}} does not agree with invoice {{2}} for {{3}}. "
        "Reminders have stopped. "
        "Please call the buyer today. See the message at {{4}} on LeadLocker."
    ),
    "seller_payment_reply": (
        "Payment update: {{1}} answered about invoice {{2}} for {{3}}. Reminders have stopped. "
        "Read the message at {{4}} on LeadLocker and decide what to do next."
    ),
    "seller_call_answered": (
        "The AI assistant spoke to {{1}} about {{2}}. Details: {{3}}. "
        "The buyer expects your call: {{4}}. See this lead at {{5}} on LeadLocker."
    ),
    "seller_whatsapp_expired": (
        "LeadLocker cannot send your WhatsApp messages, because your WhatsApp access has expired. "
        "Your leads are waiting. Please connect again at {{1}} today."
    ),
}
PAYMENT_EXAMPLE = ["Prabhat", "INV-17", "₹24,780", "https://example.com"]
SELLER_EXAMPLES = {
    "seller_hot_reply": [
        "Prabhat",
        "Caustic Soda",
        "Noida",
        "+919812345678",
        "https://example.com",
    ],
    "seller_reply": ["Prabhat", "Caustic Soda", "Noida", "+919812345678", "https://example.com"],
    "seller_payment_paid": PAYMENT_EXAMPLE,
    "seller_payment_promise": [*PAYMENT_EXAMPLE, "15 Jan 2027"],
    "seller_payment_dispute": PAYMENT_EXAMPLE,
    "seller_payment_reply": PAYMENT_EXAMPLE,
    "seller_call_answered": [
        "Prabhat",
        "Caustic Soda",
        "500 kg, Surat, needed this week",
        "+919812345678",
        "https://example.com",
    ],
    "seller_whatsapp_expired": ["https://example.com"],
}
SUBJECTS = {
    "seller_hot_reply": "HOT lead replied",
    "seller_reply": "A lead replied",
    "seller_payment_paid": "A buyer says an invoice is paid",
    "seller_payment_promise": "A buyer promised to pay",
    "seller_payment_dispute": "A buyer does not agree with an invoice",
    "seller_payment_reply": "A buyer answered about an invoice",
    "seller_call_answered": "A buyer expects your call",
    "seller_whatsapp_expired": "Please connect WhatsApp again",
}


class Channels(NamedTuple):
    sessionmaker: async_sessionmaker[AsyncSession]
    redis: ArqRedis
    whatsapp: WhatsApp
    account: Account | None  # LeadLocker's own number
    email: EmailSender
    base_url: str


async def _send(c: Channels, seller: Seller, name: str, values: list[str]) -> str | None:
    """Returns the channel that worked."""
    if c.account:
        try:
            await c.whatsapp.send_template(
                c.account, seller.phone, meta_name(name), LANGUAGE, values
            )
            return "whatsapp"
        except WhatsAppError as exc:
            log.warning("Alert to seller %s failed on WhatsApp: %s", seller.id, exc)
    sent = await c.email.send(seller.email, SUBJECTS[name], fill(SELLER_TEMPLATES[name], values))
    return "email" if sent else None


async def _alert(
    c: Channels,
    seller: Seller,
    name: str,
    values: list[str],
    payload: dict,
    lead_id: UUID | None,
    limit: int,
) -> None:
    counter = f"alerts:{seller.id}:{datetime.now(IST).date()}"
    async with c.redis.pipeline(transaction=True) as pipe:
        count, _ = await pipe.incr(counter).expire(counter, 2 * 86400).execute()
    channel, reason = None, None
    if count > limit:
        reason = "daily_limit"
    else:
        channel = await _send(c, seller, name, values)
        if channel is None and c.account is None:
            reason = "no_channel"
    if channel is None:
        await c.redis.decr(counter)
        if reason is None:
            log.error("Seller %s could not be alerted; trying again soon", seller.id)
            return  # nothing recorded, so the regular check tries again
    async with c.sessionmaker() as db:
        payload = payload | {"channel": channel} | ({"reason": reason} if reason else {})
        db.add(Event(seller_id=seller.id, lead_id=lead_id, type="seller_notified", payload=payload))
        if channel == "whatsapp":
            await add_usage(db, seller.id, "alert", this_month(), 1, price("UTILITY"))
        await db.commit()


def _notified(lead_id):
    """About a reply. An alert about a phone call does not make up for one about a reply."""
    return select(Event.id).where(
        Event.lead_id == lead_id,
        Event.type == "seller_notified",
        Event.payload["kind"].astext != "call",
    )


def _untold_quote_replies(*where):
    """Leads that answered a quote, which the seller has not been told about yet."""
    told = aliased(Event)
    later = select(told.id).where(
        told.lead_id == Event.lead_id, told.type == "seller_notified", told.id > Event.id
    )
    return select(Event.lead_id).where(
        Event.type == "wa_received",
        Event.payload["to_quote"].astext == "true",
        ~later.exists(),
        *where,
    )


async def alert_reply(c: Channels, lead_id: UUID) -> None:
    """On the buyer's first answer, and on the first answer to each quote."""
    if not await c.redis.set(f"alerting:{lead_id}", 1, nx=True, ex=CLAIM_SECONDS):
        return
    async with c.sessionmaker() as db:
        lead = await db.get(Lead, lead_id)
        if lead is None or lead.first_reply_at is None or lead.status == "lost":
            return
        told = await db.scalar(select(_notified(lead_id).exists()))
        if told and not await db.scalar(
            select(_untold_quote_replies(Event.lead_id == lead_id).exists())
        ):
            return
        seller = await db.get(Seller, lead.seller_id)
    hot = lead.tier == "hot"
    values = [
        one_line(lead.buyer_name, "a buyer"),
        one_line(lead.product_asked, "your product"),
        one_line(lead.buyer_city, "an unknown city"),
        one_line(lead.buyer_phone, "see LeadLocker"),
        f"{c.base_url}/leads/{lead.id}",
    ]
    await _alert(
        c,
        seller,
        "seller_hot_reply" if hot else "seller_reply",
        values,
        {"kind": "reply", "tier": lead.tier},
        lead_id,
        DAILY_LIMIT if hot else DAILY_LIMIT - KEPT_FOR_HOT,
    )


def _untold(event_type: str, *where):
    """Replies about invoices, or answered calls, which the seller has not been told about yet."""
    told = aliased(Event)
    later = select(told.id).where(
        told.lead_id == Event.lead_id, told.type == "seller_notified", told.id > Event.id
    )
    return (
        select(Event)
        .where(
            Event.type == event_type,
            Event.payload["tell"].astext == "true",
            ~later.exists(),
            *where,
        )
        .order_by(Event.id.desc())
    )


async def alert_payment(c: Channels, lead_id: UUID) -> None:
    if not await c.redis.set(f"alerting:payment:{lead_id}", 1, nx=True, ex=CLAIM_SECONDS):
        return
    async with c.sessionmaker() as db:
        event = await db.scalar(_untold("payment_reply", Event.lead_id == lead_id).limit(1))
        if event is None:
            return
        lead = await db.get(Lead, lead_id)
        seller = await db.get(Seller, lead.seller_id)
        ids = [UUID(i) for i in event.payload["invoices"]]
        invoices = (
            await db.scalars(select(Invoice).where(Invoice.id.in_(ids)).order_by(Invoice.due_date))
        ).all()
    if not invoices:  # deleted meanwhile
        return
    intent = event.payload["intent"]
    values = [
        one_line(lead.buyer_name, "a buyer"),
        one_line(", ".join(i.invoice_number for i in invoices), "-"),
        rupees(sum(i.amount for i in invoices)),
        f"{c.base_url}/leads/{invoices[0].lead_id}",
    ]
    if intent == "promise":
        values.append(indian_date(date.fromisoformat(event.payload["promised"])))
    name = "seller_payment_reply" if intent == "other" else f"seller_payment_{intent}"
    payload = {"kind": "payment", "intent": intent}
    await _alert(c, seller, name, values, payload, lead_id, DAILY_LIMIT)


async def alert_call(c: Channels, lead_id: UUID) -> None:
    """The assistant has promised that the seller will call."""
    if not await c.redis.set(f"alerting:call:{lead_id}", 1, nx=True, ex=CLAIM_SECONDS):
        return
    async with c.sessionmaker() as db:
        if await db.scalar(_untold("call_ended", Event.lead_id == lead_id).limit(1)) is None:
            return
        lead = await db.get(Lead, lead_id)
        if lead is None or lead.status == "lost":
            return
        seller = await db.get(Seller, lead.seller_id)
        answers = await db.scalar(
            select(Message.body)
            .where(Message.lead_id == lead_id, Message.channel == "voice")
            .order_by(Message.sent_at.desc())
            .limit(1)
        )
    values = [
        one_line(lead.buyer_name, "a buyer"),
        one_line(lead.product_asked, "your product"),
        one_line(summary(json.loads(answers or "{}")), "please ask, nothing clear was said"),
        one_line(lead.buyer_phone, "see LeadLocker"),
        f"{c.base_url}/leads/{lead.id}",
    ]
    limit = DAILY_LIMIT if lead.tier == "hot" else DAILY_LIMIT - KEPT_FOR_HOT
    await _alert(c, seller, "seller_call_answered", values, {"kind": "call"}, lead_id, limit)


async def without_alert(db: AsyncSession, event_type: str) -> list[UUID]:
    recent = func.now() - timedelta(hours=1), func.now() - timedelta(seconds=20)
    events = await db.scalars(_untold(event_type, Event.created_at.between(*recent)).limit(200))
    return list({event.lead_id for event in events})


async def alert_whatsapp_expired(c: Channels, seller_id: UUID) -> None:
    """Once a day while the problem lasts."""
    if not await c.redis.set(f"alerting:expired:{seller_id}", 1, nx=True, ex=86400):
        return
    async with c.sessionmaker() as db:
        seller = await db.get(Seller, seller_id)
    if seller:
        values = [f"{c.base_url}/onboarding/wa"]
        payload = {"kind": "whatsapp_expired"}
        await _alert(c, seller, "seller_whatsapp_expired", values, payload, None, DAILY_LIMIT)


async def replies_without_alert(db: AsyncSession) -> list[UUID]:
    """Alerts that were missed, for example because the queue was down."""
    recent = func.now() - timedelta(hours=1), func.now() - timedelta(seconds=20)
    leads = await db.scalars(
        select(Lead.id)
        .where(
            Lead.status != "lost",
            or_(
                and_(Lead.first_reply_at.between(*recent), ~_notified(Lead.id).exists()),
                Lead.id.in_(_untold_quote_replies(Event.created_at.between(*recent))),
            ),
        )
        .order_by(Lead.first_reply_at)
        .limit(200)
    )
    return list(leads)
