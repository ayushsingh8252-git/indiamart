"""Invoices and their payment reminders."""

from datetime import date, datetime, time, timedelta

from sqlalchemy import and_, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, Followup, Invoice, Lead, Quote
from app.services import guards
from app.services.guards import IST, PAY_STEPS
from app.services.outbound import cancel_followups
from app.services.quotes import REPLACED, win_quote

SEND_AT = time(9, tzinfo=IST)
PAY_WITHIN = timedelta(days=15)  # suggested for a new invoice
COUNTS_FOR = timedelta(days=30)  # paid within this time after our first reminder = recovered


def plan(
    due: date, sent: set[str], start: date, now: datetime, promised: bool = False
) -> dict[str, datetime]:
    """When each reminder that has not been sent goes out. None goes out before `start`.

    `promised` means the buyer named the day before `start`, so the next one goes out right then.
    """

    def slot(day: date) -> datetime:
        return datetime.combine(day, SEND_AT)

    first = start if slot(start) > now else start + timedelta(days=1)
    planned: dict[str, datetime] = {}
    previous = None
    for kind, offset in PAY_STEPS.items():
        day = due + timedelta(days=offset)
        if kind in sent:
            continue
        if offset <= 0:  # says that the invoice is not due yet, so it is never late
            if day >= first:
                planned[kind] = slot(day)
            continue
        day = first if promised and not previous and first > due else max(day, first)
        if previous:
            day = max(day, previous + timedelta(days=8))
        planned[kind], previous = slot(day), day
    # After the last step there is still one reminder for a new promise or a restart
    return planned or {"pay_15d": slot(max(first, due + timedelta(days=1)))}


async def cancel_reminders(db: AsyncSession, invoice: Invoice, reason: str) -> None:
    await db.execute(
        update(Followup)
        .where(Followup.invoice_id == invoice.id, Followup.status == "scheduled")
        .values(status="cancelled", cancelled_reason=reason)
    )


async def schedule_reminders(
    db: AsyncSession, invoice: Invoice, start: date | None = None, promised: bool = False
) -> None:
    """Call with the lead locked. Replaces what was planned."""
    await cancel_reminders(db, invoice, "rescheduled")
    now = guards.now_in_india()
    sent = await db.scalars(
        select(Followup.kind).where(
            Followup.invoice_id == invoice.id, Followup.status.in_(("sending", "sent"))
        )
    )
    ids = {"seller_id": invoice.seller_id, "lead_id": invoice.lead_id}
    planned = plan(invoice.due_date, set(sent), start or now.date(), now, promised)
    for kind, due_at in planned.items():
        # created_at is the planned time here; see guards.waited
        db.add(Followup(**ids, invoice_id=invoice.id, kind=kind, due_at=due_at, created_at=due_at))
        db.add(Event(**ids, type="followup_scheduled", payload={"kind": kind}))


def log(db: AsyncSession, invoice: Invoice, event: str, **payload) -> None:
    payload = {"invoice_id": str(invoice.id)} | payload
    db.add(Event(seller_id=invoice.seller_id, lead_id=invoice.lead_id, type=event, payload=payload))


async def add_invoice(db: AsyncSession, lead: Lead, **details) -> Invoice:
    """Call with the lead locked. An invoice means the order is won."""
    if lead.status != "won":
        lead.status = "won"
        await win_quote(db, lead.id)
        lead.first_contacted_at = lead.first_contacted_at or func.now()
    await cancel_followups(db, [lead.id], "lead_closed", payments=False)
    quote_id = await db.scalar(
        select(Quote.id)
        .where(Quote.lead_id == lead.id, Quote.status == "won")
        .order_by(Quote.sent_at.desc())
        .limit(1)
    )
    invoice = Invoice(lead_id=lead.id, seller_id=lead.seller_id, quote_id=quote_id, **details)
    db.add(invoice)
    await db.flush()
    log(db, invoice, "invoice_created")
    await schedule_reminders(db, invoice)
    return invoice


async def suggest_invoice(db: AsyncSession, quote: Quote) -> dict | None:
    """For a won quote that has no invoice yet, so that one tap is enough."""
    if quote.status != "won" or quote.lost_reason == REPLACED:
        return None
    if await db.scalar(select(select(Invoice.id).where(Invoice.lead_id == quote.lead_id).exists())):
        return None
    taken = set(
        await db.scalars(select(Invoice.invoice_number).where(Invoice.seller_id == quote.seller_id))
    )
    number = f"INV-{quote.quote_number or len(taken) + 1}"[:36]
    choices = (f"{number}-{i}" if i > 1 else number for i in range(1, len(taken) + 2))
    return {
        "invoice_number": next(n for n in choices if n not in taken),
        "amount": quote.amount,
        "due_date": guards.now_in_india().date() + PAY_WITHIN,
    }


async def mark_disputed(db: AsyncSession, invoice: Invoice, source: str) -> None:
    invoice.status = "disputed"
    await cancel_reminders(db, invoice, "disputed")
    log(db, invoice, "invoice_disputed", source=source)


async def mark_paid(db: AsyncSession, invoice: Invoice, source: str) -> None:
    invoice.status = "paid"
    invoice.paid_at = func.now()
    invoice.paid_amount = invoice.amount
    await cancel_reminders(db, invoice, "invoice_paid")
    log(db, invoice, "payment_received", source=source)


async def mark_unpaid(db: AsyncSession, invoice: Invoice) -> None:
    """Undo for paid, and the way back from a dispute. Reminders start again tomorrow."""
    invoice.status = "unpaid"
    invoice.paid_at = invoice.paid_amount = None
    log(db, invoice, "invoice_reopened")
    await schedule_reminders(db, invoice, guards.now_in_india().date() + timedelta(days=1))


def was_recovered():
    """Paid within 30 days after a reminder from us went out."""
    first_reminder = (
        select(func.min(Followup.sent_at))
        .where(Followup.invoice_id == Invoice.id, Followup.status == "sent")
        .correlate(Invoice)
        .scalar_subquery()
    )
    return and_(
        Invoice.status == "paid",
        Invoice.paid_at.between(first_reminder, first_reminder + COUNTS_FOR),
    )


async def money(db: AsyncSession, seller_id, month: datetime) -> dict[str, int]:
    """Rupees and counts for the dashboard."""
    today = guards.now_in_india().date()
    paid = and_(Invoice.status == "paid", Invoice.paid_at >= month)
    paid_day = func.date(func.timezone("Asia/Kolkata", Invoice.paid_at))
    recovered = and_(paid, was_recovered())
    overdue = and_(Invoice.status != "paid", Invoice.due_date < today)

    def total(condition):
        return func.coalesce(func.sum(Invoice.amount).filter(condition), 0)

    row = (
        await db.execute(
            select(
                func.count().label("invoices"),
                func.count().filter(Invoice.status == "paid").label("paid"),
                func.count().filter(Invoice.status != "paid").label("unpaid"),
                func.count().filter(overdue).label("late"),
                total(recovered).label("recovered"),
                total(overdue).label("overdue"),
                total(and_(paid, paid_day > Invoice.due_date)).label("overdue_paid"),
            ).where(Invoice.seller_id == seller_id)
        )
    ).one()
    return dict(row._mapping)
