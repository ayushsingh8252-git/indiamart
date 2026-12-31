"""Acts on what a buyer writes while an invoice is unpaid.

The reply has already cancelled every reminder (Section 1). This decides what comes next.
"""

from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import String, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from app.models import Event, Invoice, InvoiceIntent, Lead, Message, Seller
from app.services import guards
from app.services.guards import add_usage, this_month
from app.services.invoices import log, mark_disputed, mark_paid, schedule_reminders
from app.services.lead_scoring import budget_left
from app.services.llm import Answer, Llm
from app.services.payment_text import OTHER, SCHEMA, Reading, build_prompt, by_rules, check, clean

READ = "payment_reply"
INTENTS = {"promise": "promise_date", "other": "unknown"}  # as stored for the seller to read


async def unpaid_invoices(db: AsyncSession, seller_id: UUID, lead_ids: list[UUID]) -> list[Invoice]:
    found = await db.scalars(
        select(Invoice)
        .where(
            Invoice.seller_id == seller_id,
            Invoice.lead_id.in_(lead_ids),
            Invoice.status == "unpaid",
        )
        .order_by(Invoice.due_date, Invoice.id)
    )
    return list(found)


def meant(invoices: list[Invoice], text: str | None) -> Invoice | None:
    """Which invoice the text is about, if that is clear."""
    if len(invoices) == 1:
        return invoices[0]
    named = [i for i in invoices if clean(i.invoice_number) in clean(text or "").split()]
    return named[0] if len(named) == 1 else None


def was_read(event_id):
    """`event_id` is a number or a column."""
    done = aliased(Event)
    wanted = str(event_id) if isinstance(event_id, int) else cast(event_id, String)
    return (
        select(done.id).where(done.type == READ, done.payload["event_id"].astext == wanted).exists()
    )


async def read_reply(
    sessionmaker: async_sessionmaker[AsyncSession], llm: Llm, event_id: int
) -> UUID | None:
    """Returns the lead if the seller should be told. Safe to run twice."""
    async with sessionmaker() as db:
        event = await db.get(Event, event_id)
        if event is None or await db.scalar(select(was_read(event_id))):
            return None
        message = await db.get(Message, UUID(event.payload["message_id"]))
        if message is None:
            return None
        text, about = message.body or "", event.payload["invoices"]
        invoices = list(
            await db.scalars(select(Invoice).where(cast(Invoice.id, String).in_(about)))
        )
        seller = await db.get(Seller, event.seller_id)
        today = guards.now_in_india().date()
        one = meant(invoices, text)
        reading = OTHER
        if one:
            reading = by_rules(text, today, one.amount, one.invoice_number)
        elif invoices:
            reading = by_rules(text, today, -1, "")
        unclear = reading == OTHER and invoices and not text.startswith("[")
        ask = bool(unclear and llm.providers) and await budget_left(db, seller)

    answers: list[Answer] = []
    if ask:
        answers = await llm.ask(build_prompt(text), SCHEMA)
    if answers and answers[-1].data is not None:
        amount, number = (one.amount, one.invoice_number) if one else (-1, "")
        reading = check(answers[-1].data, text, today, amount, number)

    async with sessionmaker() as db:
        # Lock the leads in the same order as everywhere else
        lead_ids = {i.lead_id for i in invoices} | {event.lead_id}
        await db.execute(
            select(Lead.id)
            .where(Lead.id.in_(lead_ids))
            .order_by(Lead.id)
            .with_for_update(key_share=True)
        )
        if answers:
            cost = sum((a.cost_rupees for a in answers), Decimal(0))
            tokens = sum(a.tokens for a in answers)
            await add_usage(db, event.seller_id, "llm", this_month(), tokens, cost)
        if await db.scalar(select(was_read(event_id))):
            await db.commit()
            return None
        current = await unpaid_invoices(db, event.seller_id, list(lead_ids))
        current = [i for i in current if str(i.id) in about]
        reading, affected = await act(db, reading, current, one)
        for invoice in affected or current:
            db.add(
                InvoiceIntent(
                    invoice_id=invoice.id,
                    lead_id=invoice.lead_id,
                    seller_id=invoice.seller_id,
                    raw_reply=text or None,
                    intent=INTENTS.get(reading.intent, reading.intent),
                    promise_date=reading.promised,
                    dispute_reason=text[:200] if reading.intent == "dispute" else None,
                )
            )
        tell = event.payload["tell"] or reading.intent != "other"
        payload = {
            "event_id": event_id,
            "intent": reading.intent,
            "invoices": [str(i.id) for i in affected or current],
            "promised": reading.promised.isoformat() if reading.promised else None,
            "tell": bool(tell and current),
        }
        db.add(Event(seller_id=event.seller_id, lead_id=event.lead_id, type=READ, payload=payload))
        await db.commit()
        return event.lead_id if payload["tell"] else None


async def act(
    db: AsyncSession, reading: Reading, unpaid: list[Invoice], one: Invoice | None
) -> tuple[Reading, list[Invoice]]:
    """Changes only what is clear. A promise without an invoice number covers all of them."""
    chosen = [i for i in unpaid if one and i.id == one.id]
    if reading.intent == "promise":
        start = reading.promised + timedelta(days=1)
        for invoice in chosen or unpaid:
            await schedule_reminders(db, invoice, start, promised=True)
            log(db, invoice, "payment_promised", until=reading.promised.isoformat())
        return reading, chosen or unpaid
    if not chosen:
        return OTHER, []
    if reading.intent == "paid":
        await mark_paid(db, chosen[0], "buyer")
    elif reading.intent == "dispute":
        await mark_disputed(db, chosen[0], "buyer")
    return reading, chosen


async def unread_replies(db: AsyncSession) -> list[int]:
    """Replies whose job was lost, for example because the queue was down."""
    events = await db.scalars(
        select(Event.id)
        .where(
            Event.type == "wa_received",
            Event.payload.has_key("invoices"),
            Event.created_at.between(
                func.now() - timedelta(days=2), func.now() - timedelta(seconds=20)
            ),
            ~was_read(Event.id),
        )
        .order_by(Event.id)
        .limit(200)
    )
    return list(events)
