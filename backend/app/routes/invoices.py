"""Invoices: adding one, and what a seller can do with it."""

from datetime import date, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import AfterValidator, BaseModel, Field, StringConstraints
from sqlalchemy import select

from app.deps import CurrentSeller, Db
from app.models import Followup, Invoice
from app.routes.leads import OwnLead
from app.services import guards
from app.services.invoices import add_invoice, log, mark_paid, mark_unpaid, schedule_reminders
from app.services.outbound import deliver, lock_lead
from app.services.quote_pdf import MAX_AMOUNT

router = APIRouter()


def near(day: date) -> date:
    """Catches a wrong year."""
    if abs(day - guards.now_in_india().date()) > timedelta(days=366):
        raise ValueError("too far away")
    return day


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
