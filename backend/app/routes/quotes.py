"""Adding a quote, by PDF or by hand."""

import asyncio
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from starlette.datastructures import UploadFile

from app.deps import Config, CurrentSeller, Db, Queue, limit_attempts
from app.models import Lead, Quote
from app.services.outbound import lock_lead
from app.services.quote_pdf import MAX_AMOUNT, QuotePdf, read_pdf, to_rupees
from app.services.quotes import add_quote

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


def text_field(form, name: str) -> str:
    value = form.get(name)
    return value.replace("\x00", "").strip() if isinstance(value, str) else ""


@router.post("/upload")
async def upload(
    request: Request, seller: CurrentSeller, db: Db, redis: Queue, config: Config
) -> dict:
    """Form fields: file, lead_id, amount, quote_number.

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
        quote = await add_quote(db, lead, amount, number or found.number, pdf_url)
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


@router.post("/{quote_id}/amount", status_code=204)
async def set_amount(data: AmountIn, quote: OwnQuote, db: Db) -> None:
    quote.amount = data.amount
    await db.commit()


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
