"""Deleting personal details: a whole account, one buyer, or what has become too old.

Files go first. If that fails, the rows stay, and the next run finds them again.
"""

import asyncio
import logging
import shutil
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import get_settings
from app.intake import BadPayload, parse_lead
from app.models import (
    AuthToken,
    Call,
    Event,
    Followup,
    Invoice,
    Lead,
    Message,
    Quote,
    Seller,
    WebhookInbox,
)

log = logging.getLogger("arq.worker")
KEEP_FOR = timedelta(days=730)  # 24 months
WARN_BEFORE = timedelta(days=2)
BATCH = 200


class Busy(Exception):
    """A message or call to this buyer is going out right now."""


def deletes_at(seller: Seller) -> datetime | None:
    if seller.deletion_requested_at is None:
        return None
    return seller.deletion_requested_at + timedelta(days=get_settings().account_deletion_days)


async def close_account(db: AsyncSession, seller_id: UUID) -> bool:
    """Everything stops at once. False if it was asked before: the date stays the same."""
    closed = await db.execute(
        update(Seller)
        .where(Seller.id == seller_id, Seller.deletion_requested_at.is_(None))
        .values(deletion_requested_at=func.now())
    )
    if not closed.rowcount:
        return False
    db.add(Event(seller_id=seller_id, type="deletion_requested"))
    # From here on guards.py refuses everything. Cancelling needs its own transaction, because
    # a message going out now has locked its follow-up and waits for the seller
    await db.commit()
    await db.execute(
        update(Followup)
        .where(Followup.seller_id == seller_id, Followup.status == "scheduled")
        .values(status="cancelled", cancelled_reason="account_closing")
    )
    await db.commit()
    return True


async def keep_account(db: AsyncSession, seller_id: UUID) -> None:
    kept = await db.execute(
        update(Seller)
        .where(Seller.id == seller_id, Seller.deletion_requested_at.is_not(None))
        .values(deletion_requested_at=None)
    )
    if kept.rowcount:
        db.add(Event(seller_id=seller_id, type="deletion_cancelled"))
    await db.commit()


async def erase_closed_accounts(sessionmaker: async_sessionmaker[AsyncSession]) -> int:
    settings = get_settings()
    wait = timedelta(days=settings.account_deletion_days)
    due = Seller.deletion_requested_at <= func.now() - wait
    async with sessionmaker() as db:
        ids = (await db.scalars(select(Seller.id).where(due))).all()
    erased = 0
    for seller_id in ids:
        async with sessionmaker() as db:
            # Locked and checked again: they may just have decided to stay
            seller = await db.scalar(
                select(Seller).where(Seller.id == seller_id, due).with_for_update()
            )
            if seller is None:
                continue
            folder = settings.uploads_dir / str(seller_id)
            try:
                if await asyncio.to_thread(folder.exists):
                    await asyncio.to_thread(shutil.rmtree, folder)
            except OSError as exc:  # the others can still be deleted
                log.error("Files of seller %s not deleted: %s", seller_id, type(exc).__name__)
                continue
            await db.execute(delete(Event).where(Event.seller_id == seller_id))
            await db.execute(delete(Seller).where(Seller.id == seller_id))  # the rest cascades
            db.add(Event(type="account_deleted"))
            await db.commit()
            erased += 1
    return erased


async def erase_leads(db: AsyncSession, lead_ids: list[UUID]) -> None:
    """Messages, quotes, invoices, calls and consents go with the lead. Call with them locked."""
    files = await db.scalars(
        select(Quote.pdf_url).where(Quote.lead_id.in_(lead_ids), Quote.pdf_url.is_not(None))
    )
    for file in files:
        path = get_settings().uploads_dir / file
        await asyncio.to_thread(path.unlink, missing_ok=True)
    await db.execute(delete(Event).where(Event.lead_id.in_(lead_ids)))
    await db.execute(delete(Lead).where(Lead.id.in_(lead_ids)))


async def erase_buyer(db: AsyncSession, lead: Lead) -> int:
    """Every enquiry of this buyer with this seller, and IndiaMART's raw copies.

    A wish to get no more messages is kept, or we could not respect it.
    """
    seller_id, phone, ours = lead.seller_id, lead.buyer_phone, lead.im_lead_id
    same = or_(Lead.id == lead.id, Lead.buyer_phone == phone) if phone else Lead.id == lead.id
    leads = await db.scalars(
        select(Lead).where(Lead.seller_id == seller_id, same).order_by(Lead.id).with_for_update()
    )
    ids = [each.id for each in leads]
    sending = select(Followup.id).where(Followup.lead_id.in_(ids), Followup.status == "sending")
    calling = select(Call.id).where(Call.lead_id.in_(ids), Call.status == "dialing")
    if await db.scalar(select(or_(sending.exists(), calling.exists()))):
        raise Busy
    raw = await db.execute(
        select(WebhookInbox.id, WebhookInbox.raw).where(WebhookInbox.seller_id == seller_id)
    )
    copies = []
    for inbox_id, text in raw:
        try:
            details, _ = parse_lead(text)
        except BadPayload:
            continue
        if details["im_lead_id"] == ours or (phone and details["buyer_phone"] == phone):
            copies.append(inbox_id)
    await db.execute(delete(WebhookInbox).where(WebhookInbox.id.in_(copies)))
    await erase_leads(db, ids)
    db.add(Event(seller_id=seller_id, type="buyer_deleted", payload={"leads": len(ids)}))
    return len(ids)


async def erase_old(sessionmaker: async_sessionmaker[AsyncSession]) -> int:
    """Leads from more than 24 months ago, unless something has happened since."""
    limit = func.now() - KEEP_FOR

    def since(model, time):
        return select(model.id).where(model.lead_id == Lead.id, time >= limit).exists()

    old = (
        select(Lead.id)
        .where(
            Lead.created_at < limit,
            ~since(Message, Message.sent_at),
            ~since(Quote, Quote.sent_at),
            ~since(Invoice, Invoice.created_at),
            ~since(Call, Call.started_at),
        )
        .limit(BATCH)
        .with_for_update(skip_locked=True)
    )
    erased = 0
    while True:
        async with sessionmaker() as db:
            ids = list(await db.scalars(old))
            if not ids:
                break
            await erase_leads(db, ids)
            await db.commit()
            erased += len(ids)
    async with sessionmaker() as db:
        # Events without a seller say whether AI calls are stopped, so they stay
        await db.execute(
            delete(Event).where(Event.created_at < limit, Event.seller_id.is_not(None))
        )
        await db.execute(
            delete(AuthToken).where(AuthToken.expires_at < func.now() - timedelta(days=1))
        )
        await db.commit()
    return erased
