"""Adding a quote, by PDF or by hand."""

import asyncio
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import AfterValidator, BaseModel, Field
from sqlalchemy import and_, func, select
from starlette.datastructures import UploadFile

from app.deps import Config, CurrentSeller, Db, Queue, limit_attempts
from app.models import Event, Followup, Lead, Quote
from app.routes.leads import (
    PAGE_SIZE,
    LeadBrief,
    QuoteOut,
    followups_of,
    matches,
    near,
    thread_of,
    win_lead,
)
from app.services import guards
from app.services.invoices import add_invoice, suggest_invoice
from app.services.outbound import lock_lead
from app.services.quote_pdf import MAX_AMOUNT, QuotePdf, read_pdf, to_rupees
from app.services.quotes import REPLACED, add_quote

router = APIRouter(prefix="/quotes")
MAX_PDF = 5 * 1024 * 1024
CLOSED = ("won", "lost", "spam")


async def find_lead(db: Db, seller: CurrentSeller, phones: list[str]) -> Lead:
    """The newest open lead of the one buyer whose number is in the PDF."""
    own = {seller.phone, seller.wa_number}
    phones = [p for p in phones if p not in own]
    leads = (
        await db.scalars(
            select(Lead)
            .where(Lead.seller_id == seller.id, Lead.buyer_phone.in_(phones))
            .order_by(Lead.created_at.desc())
        )
    ).all()
    if len({lead.buyer_phone for lead in leads}) != 1:
        raise HTTPException(409, "buyer_not_found")
    return next((lead for lead in leads if lead.status not in CLOSED), leads[0])


def read_date(text: str) -> date | None:
    try:
        return near(date.fromisoformat(text)) if text else None
    except ValueError:
        raise HTTPException(422, "valid_until") from None


def date_from_pdf(text: str | None) -> date | None:
    """A date that has passed, or is far away, was probably read wrongly."""
    day = date.fromisoformat(text) if text else None
    today = guards.now_in_india().date()
    return day if day and today <= day <= today + timedelta(days=366) else None


def text_field(form, name: str) -> str:
    value = form.get(name)
    return value.replace("\x00", "").strip() if isinstance(value, str) else ""


@router.post("/upload")
async def upload(
    request: Request, seller: CurrentSeller, db: Db, redis: Queue, config: Config
) -> dict:
    """Form fields: file, lead_id, amount, quote_number, valid_until.

    A PDF alone is enough if it shows the buyer's number. Without a PDF, lead_id and amount are
    needed. What the seller typed wins over what the PDF says.
    """
    # The form is read here, not by FastAPI, which would accept any size before checking the login
    size = request.headers.get("content-length", "")
    if not size.isdigit() or int(size) > MAX_PDF + 64 * 1024:
        raise HTTPException(413, "pdf_too_big")
    await limit_attempts(redis, f"limit:quote:{seller.id}", 60, 15 * 60)
    async with request.form(max_files=1, max_fields=10) as form:
        typed_amount = text_field(form, "amount")
        amount = to_rupees(typed_amount) if typed_amount else None
        if typed_amount and amount is None:
            raise HTTPException(422, "amount")
        number = text_field(form, "quote_number")[:40] or None
        lead_id = None
        if text_field(form, "lead_id"):
            try:
                lead_id = UUID(text_field(form, "lead_id"))
            except ValueError:
                raise HTTPException(404, "no_such_lead") from None
        valid_until = read_date(text_field(form, "valid_until"))
        file = form.get("file")
        data = await file.read(MAX_PDF + 1) if isinstance(file, UploadFile) else b""
    if len(data) > MAX_PDF:
        raise HTTPException(413, "pdf_too_big")
    if data and b"%PDF-" not in data[:1024]:
        raise HTTPException(422, "not_a_pdf")
    if not data and not (lead_id and amount):
        raise HTTPException(422, "quote_empty")

    pdf_url = path = None
    if data:
        pdf_url = f"{seller.id}/{uuid4()}.pdf"
        path = config.uploads_dir / pdf_url
        await asyncio.to_thread(save, path, data)
    try:
        found = await read_pdf(path) if path else QuotePdf()
        lead = await find_lead(db, seller, found.phones) if lead_id is None else None
        lead = await lock_lead(db, lead.id if lead else lead_id)
        if lead is None or lead.seller_id != seller.id:
            raise HTTPException(404, "no_such_lead")
        await db.refresh(lead)
        if lead.status in CLOSED:
            raise HTTPException(409, "lead_closed")
        amount = amount or found.amount
        valid = valid_until or date_from_pdf(found.valid_until)
        quote = await add_quote(db, lead, amount, number or found.number, pdf_url, valid)
        result = {"lead_id": lead.id, "quote_id": quote.id, "amount": amount}
        await db.commit()
    except BaseException:
        if path:
            path.unlink(missing_ok=True)
        raise
    return result


def save(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


async def own_quote(quote_id: UUID, seller: CurrentSeller, db: Db) -> Quote:
    quote = await db.get(Quote, quote_id)
    if quote is None or quote.seller_id != seller.id:
        raise HTTPException(404, "no_such_quote")
    return quote


OwnQuote = Annotated[Quote, Depends(own_quote)]


class AmountIn(BaseModel):
    amount: int = Field(gt=0, le=MAX_AMOUNT)
    valid_until: Annotated[date, AfterValidator(near)] | None = None


@router.post("/{quote_id}/amount", status_code=204)
async def set_amount(data: AmountIn, quote: OwnQuote, db: Db) -> None:
    quote.amount = data.amount
    if "valid_until" in data.model_fields_set:
        quote.valid_until = data.valid_until
    await db.commit()


async def locked_quote(quote: OwnQuote, db: Db) -> tuple[Quote, Lead]:
    lead = await lock_lead(db, quote.lead_id)
    await db.refresh(lead)
    await db.refresh(quote)
    if quote.lost_reason == REPLACED:
        raise HTTPException(409, "quote_replaced")
    return quote, lead


LockedQuote = Annotated[tuple[Quote, Lead], Depends(locked_quote)]


@router.post("/{quote_id}/won")
async def won(found: LockedQuote, db: Db) -> dict:
    """Also answers with an invoice that can be created in one tap."""
    quote, lead = found
    await win_lead(db, lead)
    await db.flush()
    await db.refresh(quote)
    suggested = await suggest_invoice(db, quote)
    await db.commit()
    return {"suggested_invoice": suggested}


@router.post("/{quote_id}/invoice")
async def create_invoice(found: LockedQuote, db: Db) -> dict:
    """The suggested invoice, exactly as shown."""
    quote, lead = found
    suggested = await suggest_invoice(db, quote)
    if suggested is None:
        raise HTTPException(409, "invoice_exists_already")
    if not suggested["amount"]:
        raise HTTPException(422, "amount")
    invoice = await add_invoice(db, lead, **suggested)
    result = {"invoice_id": invoice.id}
    await db.commit()
    return result


@router.post("/{quote_id}/delete", status_code=204)
async def delete(found: LockedQuote, db: Db, config: Config) -> None:
    """For mistakes. Once the buyer has answered, the quote is part of the story."""
    quote, lead = found
    if quote.status != "sent":
        raise HTTPException(409, "quote_answered")
    if lead.status == "quote_sent":
        lead.status = "replied" if lead.first_reply_at else "first_sent"
    payload = {"quote_id": str(quote.id)}
    db.add(Event(seller_id=lead.seller_id, lead_id=lead.id, type="quote_deleted", payload=payload))
    path = config.uploads_dir / quote.pdf_url if quote.pdf_url else None
    await db.delete(quote)
    await db.commit()
    if path:
        path.unlink(missing_ok=True)


FILTERS = {
    "all": (),
    "waiting": ("sent",),
    "answered": ("replied", "negotiating"),
    "won": ("won",),
    "lost": ("lost",),
}


class QuoteRow(QuoteOut):
    lead: LeadBrief
    reminders_left: int
    next_reminder: datetime | None


@router.get("")
async def list_quotes(
    seller: CurrentSeller,
    db: Db,
    show: Literal["all", "waiting", "answered", "won", "lost"] = "all",
    lead_id: UUID | None = None,
    q: Annotated[str, Query(max_length=100)] = "",
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
) -> dict:
    where = [Quote.seller_id == seller.id, Quote.lost_reason.is_distinct_from(REPLACED)]
    if FILTERS[show]:
        where.append(Quote.status.in_(FILTERS[show]))
    if lead_id:
        where.append(Quote.lead_id == lead_id)
    if q.strip():
        where.append(matches(q.strip(), Quote.quote_number))
    planned = and_(Followup.quote_id == Quote.id, Followup.status == "scheduled")
    left = select(func.count()).select_from(Followup).where(planned).scalar_subquery()
    soonest = select(func.min(Followup.due_at)).where(planned).scalar_subquery()
    found = await db.execute(
        select(Quote, Lead, left, soonest)
        .join(Lead, Lead.id == Quote.lead_id)
        .where(*where)
        .order_by(Quote.sent_at.desc(), Quote.id)
        .limit(PAGE_SIZE)
        .offset((page - 1) * PAGE_SIZE)
    )
    rows = [
        QuoteRow(
            **QuoteOut.model_validate(quote).model_dump(exclude={"has_pdf"}),
            pdf_url=quote.pdf_url,
            lead=LeadBrief.model_validate(lead),
            reminders_left=count,
            next_reminder=due,
        )
        for quote, lead, count, due in found
    ]
    total = await db.scalar(select(func.count()).select_from(Quote).join(Lead).where(*where))
    return {"quotes": rows, "total": total, "pages": max(1, -(-total // PAGE_SIZE))}


@router.get("/{quote_id}")
async def quote_detail(quote: OwnQuote, db: Db) -> dict:
    lead = await db.get(Lead, quote.lead_id)
    return {
        "quote": QuoteOut.model_validate(quote),
        "lead": LeadBrief.model_validate(lead),
        "followups": await followups_of(db, Followup.quote_id == quote.id),
        "messages": await thread_of(db, lead.id),
        "suggested_invoice": await suggest_invoice(db, quote),
    }


@router.get("/{quote_id}/pdf")
async def download(quote: OwnQuote, config: Config) -> FileResponse:
    path = config.uploads_dir / quote.pdf_url if quote.pdf_url else None
    if path is None or not path.is_file():
        raise HTTPException(404, "no_file")
    return FileResponse(
        path,
        media_type="application/pdf",
        filename="quote.pdf",
        content_disposition_type="inline",
        headers={"x-content-type-options": "nosniff", "cache-control": "private, no-store"},
    )
