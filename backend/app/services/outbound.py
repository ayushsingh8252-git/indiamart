"""Sends one scheduled message.

Three steps, so that a crash can lose a message but never send it twice:
claim it (guards run here, under locks), call WhatsApp, record the result.
"""

import asyncio
import logging
import re
from datetime import timedelta
from pathlib import Path
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import func, select, text, true, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import get_settings
from app.models import (
    Event,
    Followup,
    Invoice,
    Lead,
    Message,
    Quote,
    Seller,
    SellerSettings,
    WaTemplate,
)
from app.services import guards
from app.services.call_lock import may_call
from app.services.catalogue import find_price
from app.services.templates import (
    PDF_TEMPLATES,
    account_for,
    indian_date,
    invoice_values,
    meta_name,
    render,
    template_values,
)
from app.services.whatsapp import Document, WhatsApp, WhatsAppError

TEMPLATE_FOR_KIND = {
    "first_reply": "first_reply",
    "chase_d1": "followup_1",
    "chase_d3": "followup_1",
    "chase_d7": "followup_2",
    **{kind: kind for kind in (*guards.QUOTE_CHASES, *guards.PAY_STEPS)},
}
log = logging.getLogger("arq.worker")
ACTIVE = text("status = 'scheduled' AND invoice_id IS NULL")
RETRY_IN = timedelta(minutes=5)
TOKEN_EXPIRED = 190
CARD_MISSING = 131042  # the seller must add a payment card at Meta
RETRY_AFTER_EXPIRY = timedelta(minutes=30)
RETRY_FOR = timedelta(hours=24)


async def lock_lead(db: AsyncSession, lead_id: UUID) -> Lead | None:
    """Sending and receiving both lock the lead first, so a reply and a send cannot overlap."""
    return await db.scalar(select(Lead).where(Lead.id == lead_id).with_for_update(key_share=True))


async def cancel_followups(
    db: AsyncSession, lead_ids: list[UUID], reason: str, payments: bool = True
) -> int:
    """`payments=False` keeps payment reminders, which do not depend on the sale."""
    result = await db.execute(
        update(Followup)
        .where(
            Followup.lead_id.in_(lead_ids),
            Followup.status == "scheduled",
            true() if payments else Followup.invoice_id.is_(None),
        )
        .values(status="cancelled", cancelled_reason=reason)
    )
    return result.rowcount


async def wrote_since(db: AsyncSession, lead: Lead, followup: Followup) -> bool:
    """Whether the buyer wrote after this message started to go out."""
    answer = (
        select(Message.id)
        .join(Lead, Lead.id == Message.lead_id)
        .where(
            Lead.seller_id == lead.seller_id,
            Lead.buyer_phone == lead.buyer_phone,
            Message.direction == "in",
            Message.sent_at >= followup.sent_at,
        )
    )
    return bool(await db.scalar(select(answer.exists())))


async def schedule_chases(db: AsyncSession, lead: Lead, first_reply: Followup) -> None:
    """Three reminders, unless something happened while the first reply was going out."""
    if lead.status != "first_sent":  # for example, the seller has sent a quote
        return
    if lead.first_reply_at or await wrote_since(db, lead, first_reply):
        return
    ids = {"seller_id": lead.seller_id, "lead_id": lead.id}
    for kind, delay in guards.CHASES.items():
        added = await db.scalar(
            insert(Followup)
            .values(**ids, kind=kind, due_at=func.now() + delay)
            .on_conflict_do_nothing(index_elements=["lead_id", "kind"], index_where=ACTIVE)
            .returning(Followup.id)
        )
        if added:
            db.add(Event(**ids, type="followup_scheduled", payload={"kind": kind}))


async def schedule_call(db: AsyncSession, lead: Lead, first_reply: Followup) -> None:
    """If the first message stays unanswered, an AI assistant phones once."""
    if not may_call(get_settings(), lead.buyer_phone) or lead.tier not in ("hot", "warm"):
        return
    settings = await db.get(SellerSettings, lead.seller_id)
    if not (settings and settings.voice_enabled) or lead.status != "first_sent":
        return
    if lead.first_reply_at or await wrote_since(db, lead, first_reply):
        return
    planned = select(Followup.id).where(
        Followup.lead_id == lead.id, Followup.kind == guards.VOICE_CALL
    )
    if await db.scalar(select(planned.exists())):
        return
    ids = {"seller_id": lead.seller_id, "lead_id": lead.id}
    db.add(Followup(**ids, kind=guards.VOICE_CALL, due_at=func.now() + guards.first_call_in()))
    db.add(Event(**ids, type="followup_scheduled", payload={"kind": guards.VOICE_CALL}))


async def quote_document(quote: Quote) -> Document | None:
    """None if there is no PDF, or it cannot be read; then the message goes without it."""
    if quote.pdf_url is None:
        return None
    path: Path = get_settings().uploads_dir / quote.pdf_url
    try:
        data = await asyncio.to_thread(path.read_bytes)
    except OSError:
        log.error("The PDF of quote %s is missing", quote.id)
        return None
    number = re.sub(r"[^A-Za-z0-9]+", "-", quote.quote_number or "").strip("-")
    return Document(f"Quote-{number}.pdf" if number else "Quote.pdf", data)


def still_valid(quote: Quote) -> bool:
    return quote.valid_until is not None and quote.valid_until >= guards.now_in_india().date()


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
        quote = await db.get(Quote, followup.quote_id) if followup.quote_id else None
        invoice = await db.get(Invoice, followup.invoice_id) if followup.invoice_id else None
        if invoice:
            values = invoice_values(lead, seller, invoice)
        if quote and name == "quote_d7" and still_valid(quote):
            with_date = await db.get(WaTemplate, (seller.id, "quote_d7_valid"))
            if with_date and with_date.status == "APPROVED":
                name, template = "quote_d7_valid", with_date
                values.append(indian_date(quote.valid_until))
        document = pdf_url = no_pdf = None
        if quote and f"{name}_pdf" in PDF_TEMPLATES:
            with_pdf = await db.get(WaTemplate, (seller.id, f"{name}_pdf"))
            if with_pdf and with_pdf.status == "APPROVED":
                document = await quote_document(quote)
            if document:
                name, template, pdf_url = f"{name}_pdf", with_pdf, quote.pdf_url
            else:
                approved = with_pdf and with_pdf.status == "APPROVED"
                no_pdf = "file_missing" if approved else "text_not_approved"
                no_pdf = no_pdf if quote.pdf_url else "no_pdf_given"
        account = account_for(seller)
        ids = {"seller_id": seller.id, "lead_id": lead.id}

        block = await guards.check_whatsapp(
            db,
            followup,
            lead,
            seller,
            template,
            quote,
            invoice,
            connected=account is not None,
            manual=manual,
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
        message_id = await whatsapp.send_template(
            account, phone, meta_name(name), language, values, document
        )
    except WhatsAppError as exc:
        error = exc

    async with sessionmaker() as db:
        lead = await lock_lead(db, lead.id)
        if lead is None:  # deleted meanwhile
            return Delivery("skipped")
        followup = await db.get(Followup, followup_id)
        if followup is None:  # its invoice was deleted meanwhile
            return Delivery("sent" if message_id else "failed")
        quote = await db.get(Quote, followup.quote_id) if followup.quote_id else None
        if error:
            await guards.add_usage(db, seller.id, "whatsapp", month, -1, -cost)
            expired = error.code == TOKEN_EXPIRED
            still_wanted = not guards.answered(followup, lead, quote)
            if followup.invoice_id:
                invoice = await db.get(Invoice, followup.invoice_id)
                still_wanted = invoice.status == "unpaid" and not await wrote_since(
                    db, lead, followup
                )
            no_card = error.code == CARD_MISSING
            may_retry = error.retry or expired or no_card  # wait until the seller has fixed it
            if may_retry and guards.waited(followup) < RETRY_FOR and still_wanted:
                followup.status = "scheduled"
                followup.sent_at = None
                followup.due_at = func.now() + (
                    RETRY_AFTER_EXPIRY if expired or no_card else RETRY_IN
                )
                if no_card:
                    payload = {"kind": followup.kind, "code": error.code, "retry": True}
                    db.add(Event(**ids, type="wa_failed", payload=payload))
            else:
                followup.status = "failed"
                followup.cancelled_reason = f"meta_{error.code or 'no_answer'}"
                payload = {"kind": followup.kind, "code": error.code}
                db.add(Event(**ids, type="wa_failed", payload=payload))
        else:
            followup.status = "sent"
            message = Message(
                **ids,
                direction="out",
                channel="whatsapp",
                template_name=name,
                body=render(name, values),
                media_url=pdf_url,
                wa_message_id=message_id,
            )
            db.add(message)
            await db.flush()
            lead.first_contacted_at = lead.first_contacted_at or func.now()
            if lead.status in ("new", "scored"):
                lead.status = "first_sent"
            payload = {"kind": followup.kind, "category": category}
            payload |= {"followup_id": str(followup.id), "message_id": str(message.id)}
            db.add(Event(**ids, type="wa_sent", payload=payload))
            if no_pdf:
                payload = {"quote_id": str(followup.quote_id), "reason": no_pdf}
                db.add(Event(**ids, type="attachment_missing", payload=payload))
            if followup.kind == "first_reply":
                await schedule_chases(db, lead, followup)
                await schedule_call(db, lead, followup)
        await db.commit()
        outcome = {"scheduled": "waiting"}.get(followup.status, followup.status)
    expired = error is not None and error.code == TOKEN_EXPIRED
    return Delivery(outcome, ids["seller_id"] if expired else None)
