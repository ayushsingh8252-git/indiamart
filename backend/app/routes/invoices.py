"""Invoices: adding one, and what a seller can do with it."""

from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import and_, case, func, select

from app.deps import CurrentSeller, Db
from app.models import Followup, Invoice, InvoiceIntent, Lead, Quote
from app.routes.leads import (
    PAGE_SIZE,
    InvoiceOut,
    LeadBrief,
    OwnLead,
    followups_of,
    invoice_out,
    matches,
    near,
    thread_of,
)
from app.services import guards
from app.services.invoices import (
    add_invoice,
    log,
    mark_disputed,
    mark_paid,
    mark_unpaid,
    schedule_reminders,
    suggest_invoice,
    was_recovered,
)
from app.services.outbound import deliver, lock_lead
from app.services.quote_pdf import MAX_AMOUNT
from app.services.quotes import REPLACED

router = APIRouter()


Text = StringConstraints(
    strip_whitespace=True, min_length=1, max_length=40, pattern=r"^[^\x00\n]+$"
)
Link = StringConstraints(strip_whitespace=True, max_length=300, pattern=r"^https?://[^\s\x00]+$")


class InvoiceIn(BaseModel):
    invoice_number: Annotated[str, Text]
    amount: int = Field(gt=0, le=MAX_AMOUNT)
    due_date: Annotated[date, AfterValidator(near)]
    payment_link: Annotated[str, Link] | None = None


@router.post("/leads/{lead_id}/invoices", status_code=204)
async def create(data: InvoiceIn, lead: OwnLead, db: Db) -> None:
    if lead.status in ("lost", "spam"):
        raise HTTPException(409, "lead_closed")
    same = select(Invoice.id).where(
        Invoice.seller_id == lead.seller_id, Invoice.invoice_number == data.invoice_number
    )
    if await db.scalar(select(same.exists())):
        raise HTTPException(409, "invoice_exists")
    await add_invoice(db, lead, **data.model_dump())
    await db.commit()


async def own_invoice(invoice_id: UUID, seller: CurrentSeller, db: Db) -> Invoice:
    invoice = await db.get(Invoice, invoice_id)
    if invoice is None or invoice.seller_id != seller.id:
        raise HTTPException(404, "no_such_invoice")
    await lock_lead(db, invoice.lead_id)
    await db.refresh(invoice)
    return invoice


OwnInvoice = Annotated[Invoice, Depends(own_invoice)]


@router.post("/invoices/{invoice_id}/paid", status_code=204)
async def paid(invoice: OwnInvoice, db: Db) -> None:
    if invoice.status != "paid":
        await mark_paid(db, invoice, "seller")
    else:  # the buyer said so, and the seller has now seen the money
        log(db, invoice, "payment_confirmed")
    await db.commit()


@router.post("/invoices/{invoice_id}/unpaid", status_code=204)
async def unpaid(invoice: OwnInvoice, db: Db) -> None:
    """Undo for "paid", or the dispute is settled."""
    if invoice.status != "unpaid":
        await mark_unpaid(db, invoice)
    await db.commit()


@router.post("/invoices/{invoice_id}/dispute", status_code=204)
async def dispute(invoice: OwnInvoice, db: Db) -> None:
    """The buyer told the seller about a problem. Reminders stop until it is settled."""
    if invoice.status == "paid":
        raise HTTPException(409, "invoice_paid")
    if invoice.status == "unpaid":
        await mark_disputed(db, invoice, "seller")
    await db.commit()


@router.post("/invoices/{invoice_id}/restart", status_code=204)
async def restart(invoice: OwnInvoice, db: Db) -> None:
    """After a reply has stopped the reminders."""
    if invoice.status != "unpaid":
        raise HTTPException(409, "nothing_to_send")
    await schedule_reminders(db, invoice, guards.now_in_india().date() + timedelta(days=1))
    log(db, invoice, "reminders_restarted")
    await db.commit()


@router.post("/invoices/{invoice_id}/delete", status_code=204)
async def delete(invoice: OwnInvoice, db: Db) -> None:
    """For typing mistakes. A paid invoice must be set to unpaid first."""
    if invoice.status == "paid":
        raise HTTPException(409, "invoice_paid")
    log(db, invoice, "invoice_deleted")
    await db.delete(invoice)
    await db.commit()


@router.post("/invoices/{invoice_id}/send")
async def send_now(invoice: OwnInvoice, db: Db, request: Request) -> dict[str, str]:
    followup = await db.scalar(
        select(Followup)
        .where(Followup.invoice_id == invoice.id, Followup.status == "scheduled")
        .order_by(Followup.due_at)
        .limit(1)
    )
    if followup is None:
        raise HTTPException(409, "nothing_to_send")
    followup_id = followup.id
    log(db, invoice, "seller_sent_now", kind=followup.kind)
    await db.commit()
    state = request.app.state
    result = await deliver(state.sessionmaker, state.whatsapp, followup_id, manual=True)
    return {"outcome": result.outcome}


class InvoiceRow(InvoiceOut):
    lead: LeadBrief
    days_late: int
    next_reminder: datetime | None


class IntentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    raw_reply: str | None
    intent: str
    promise_date: date | None
    parsed_at: datetime


def days_late(invoice: Invoice) -> int:
    late = (guards.now_in_india().date() - invoice.due_date).days
    return max(late, 0) if invoice.status != "paid" else 0


@router.get("/invoices")
async def list_invoices(
    seller: CurrentSeller,
    db: Db,
    show: Literal["all", "unpaid", "late", "paid", "disputed"] = "all",
    q: Annotated[str, Query(max_length=100)] = "",
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
) -> dict:
    """The most overdue first; paid ones at the end."""
    where = [Invoice.seller_id == seller.id]
    if show == "late":
        where += [Invoice.status != "paid", Invoice.due_date < guards.now_in_india().date()]
    elif show != "all":
        where.append(Invoice.status == show)
    if q.strip():
        where.append(matches(q.strip(), Invoice.invoice_number))
    soonest = (
        select(func.min(Followup.due_at))
        .where(and_(Followup.invoice_id == Invoice.id, Followup.status == "scheduled"))
        .scalar_subquery()
    )
    paid = Invoice.status == "paid"
    found = await db.execute(
        select(Invoice, Lead, was_recovered(), soonest)
        .join(Lead, Lead.id == Invoice.lead_id)
        .where(*where)
        .order_by(
            paid,
            Invoice.paid_at.desc().nulls_last(),
            case((~paid, Invoice.due_date)),
            Invoice.id,
        )
        .limit(PAGE_SIZE)
        .offset((page - 1) * PAGE_SIZE)
    )
    rows = [
        InvoiceRow(
            **invoice_out(invoice, recovered).model_dump(),
            lead=LeadBrief.model_validate(lead),
            days_late=days_late(invoice),
            next_reminder=due,
        )
        for invoice, lead, recovered, due in found
    ]
    total = await db.scalar(select(func.count()).select_from(Invoice).join(Lead).where(*where))
    return {"invoices": rows, "total": total, "pages": max(1, -(-total // PAGE_SIZE))}


@router.get("/invoices/suggested")
async def suggested(seller: CurrentSeller, db: Db) -> list[dict]:
    """Won quotes without an invoice, newest first: one tap starts the reminders."""
    has_invoice = select(Invoice.id).where(Invoice.lead_id == Quote.lead_id)
    found = await db.execute(
        select(Quote, Lead)
        .join(Lead, Lead.id == Quote.lead_id)
        .where(
            Quote.seller_id == seller.id,
            Quote.status == "won",
            Quote.lost_reason.is_distinct_from(REPLACED),
            Quote.won_at > func.now() - timedelta(days=60),
            ~has_invoice.exists(),
        )
        .order_by(Quote.won_at.desc())
        .limit(10)
    )
    return [
        {
            "quote_id": quote.id,
            "lead": LeadBrief.model_validate(lead),
            "invoice": await suggest_invoice(db, quote),
        }
        for quote, lead in found.all()
    ]


@router.get("/invoices/{invoice_id}")
async def invoice_detail(invoice_id: UUID, seller: CurrentSeller, db: Db) -> dict:
    row = (
        await db.execute(
            select(Invoice, was_recovered()).where(
                Invoice.id == invoice_id, Invoice.seller_id == seller.id
            )
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(404, "no_such_invoice")
    invoice, recovered = row
    intents = await db.scalars(
        select(InvoiceIntent)
        .where(InvoiceIntent.invoice_id == invoice.id)
        .order_by(InvoiceIntent.parsed_at.desc())
    )
    return {
        "invoice": invoice_out(invoice, recovered),
        "days_late": days_late(invoice),
        "lead": LeadBrief.model_validate(await db.get(Lead, invoice.lead_id)),
        "followups": await followups_of(db, Followup.invoice_id == invoice.id),
        "messages": await thread_of(db, invoice.lead_id),
        "answers": [IntentOut.model_validate(i) for i in intents],
    }
