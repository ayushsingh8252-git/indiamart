"""Records a quote the seller has sent, and plans its reminders."""

from datetime import date
from uuid import UUID

from sqlalchemy import String, cast, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, Followup, Lead, Quote
from app.services.guards import QUOTE_CHASES
from app.services.outbound import cancel_followups

OPEN = ("sent", "replied", "negotiating")
REPLACED = "replaced"


def was_answered():
    """Whether the buyer wrote after getting this quote."""
    return (
        select(Event.id)
        .where(
            Event.lead_id == Quote.lead_id,
            Event.type == "quote_replied",
            Event.payload["quote_id"].astext == cast(Quote.id, String),
        )
        .exists()
    )


async def add_quote(
    db: AsyncSession,
    lead: Lead,
    amount: int | None,
    number: str | None,
    pdf_url: str | None,
    valid_until: date | None = None,
) -> Quote:
    """Call with the lead locked. A new quote takes the place of an earlier one."""
    ids = {"seller_id": lead.seller_id, "lead_id": lead.id}
    await cancel_followups(db, [lead.id], "quote_sent", payments=False)
    await db.execute(
        update(Quote)
        .where(Quote.lead_id == lead.id, Quote.status.in_(OPEN))
        .values(status="lost", lost_reason=REPLACED)
    )
    details = {"quote_number": number, "pdf_url": pdf_url, "valid_until": valid_until}
    quote = Quote(**ids, amount=amount, **details)
    db.add(quote)
    await db.flush()
    lead.status = "quote_sent"
    lead.first_contacted_at = lead.first_contacted_at or func.now()
    payload = {
        "quote_id": str(quote.id),
        "method": "pdf" if pdf_url else "manual",
        "has_amount": amount is not None,
    }
    db.add(Event(**ids, type="quote_captured", payload=payload))
    for kind, delay in QUOTE_CHASES.items():
        db.add(Followup(**ids, quote_id=quote.id, kind=kind, due_at=func.now() + delay))
        db.add(Event(**ids, type="followup_scheduled", payload={"kind": kind}))
    return quote


async def mark_answered(db: AsyncSession, lead_ids: list[UUID]) -> bool:
    """The buyer wrote. True if a quote was waiting for that."""
    answered = await db.execute(
        update(Quote)
        .where(Quote.lead_id.in_(lead_ids), Quote.status == "sent")
        .values(status="replied")
        .returning(Quote.id, Quote.lead_id, Quote.seller_id)
    )
    rows = answered.all()
    for row in rows:
        payload = {"quote_id": str(row.id)}
        db.add(
            Event(
                seller_id=row.seller_id, lead_id=row.lead_id, type="quote_replied", payload=payload
            )
        )
    return bool(rows)


async def close_quotes(db: AsyncSession, lead_ids: list[UUID], reason: str) -> None:
    await db.execute(
        update(Quote)
        .where(Quote.lead_id.in_(lead_ids), Quote.status.in_(OPEN))
        .values(status="lost", lost_reason=reason)
    )


def _current(lead_id: UUID):
    return (Quote.lead_id == lead_id, Quote.lost_reason.is_distinct_from(REPLACED))


async def win_quote(db: AsyncSession, lead_id: UUID) -> None:
    won = await db.execute(
        update(Quote)
        .where(*_current(lead_id), Quote.status != "won")
        .values(status="won", won_at=func.now(), lost_reason=None)
        .returning(Quote.id, Quote.seller_id)
    )
    for quote_id, seller_id in won.all():
        payload = {"quote_id": str(quote_id)}
        db.add(Event(seller_id=seller_id, lead_id=lead_id, type="quote_won", payload=payload))


async def reopen_quote(db: AsyncSession, lead_id: UUID) -> None:
    quote = await db.scalar(
        select(Quote).where(*_current(lead_id), Quote.status.in_(("won", "lost")))
    )
    if quote is None:
        return
    answered = await db.scalar(select(Quote.id).where(Quote.id == quote.id, was_answered()))
    quote.status = "replied" if answered else "sent"
    quote.won_at = quote.lost_reason = None
