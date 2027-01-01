"""Handles what Meta sends us: buyer replies, failed deliveries and template decisions.

Meta repeats and reorders deliveries for up to 7 days, so everything here is safe to run again.
"""

import re
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import DndSuppression, Event, Followup, Lead, Message, Quote, Seller, WaTemplate
from app.security import decrypt
from app.services.guards import OPTED_OUT, PAY_STEPS
from app.services.outbound import cancel_followups
from app.services.payment_replies import meant, unpaid_invoices
from app.services.quotes import close_quotes, mark_answered, reopen_quote

STOP_WORDS = {"stop", "unsubscribe", "stop messages", "band karo", "बंद करो", "बंद करें", "रोकें"}
APPROVED_AGAIN = {"APPROVED", "REINSTATED", "UNARCHIVED"}
UNUSABLE = {"ARCHIVED", "DELETED", "DISABLED", "PAUSED", "PENDING", "PENDING_DELETION", "REJECTED"}

Json = dict[str, Any]


def dicts(value: Any) -> list[Json]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def text_of(message: Json) -> str:
    """What the buyer wrote or tapped. Files are shown by type, such as [image]."""
    kind = str(message.get("type") or "unknown")
    part = message.get(kind)
    part = part if isinstance(part, dict) else {}
    if kind == "interactive":
        reply = part.get("button_reply") or part.get("list_reply") or {}
        text = reply.get("title")
    else:
        text = part.get("body") if kind == "text" else part.get("text") or part.get("caption")
    text = text if isinstance(text, str) else ""
    return text.replace("\x00", "").encode("utf-8", "replace").decode().strip() or f"[{kind}]"


def is_stop(text: str) -> bool:
    return " ".join(re.sub(r"[.!,।*\"']", " ", text).casefold().split()) in STOP_WORDS


Job = tuple[str, str]  # name of the worker's function, and its argument


async def handle_reply(db: AsyncSession, seller_id: UUID, message: Json) -> Job | None:
    """Returns what the worker should do next.

    The seller is told about a first answer, an answer to a quote, and anything about money.
    """
    message_id, context = message.get("id"), message.get("context")
    if not isinstance(message_id, str) or message.get("type") == "system":
        return None  # "system" is a notice from WhatsApp, not something the buyer wrote
    quoted_id = context.get("id") if isinstance(context, dict) else None
    quoted_lead = quoted_text = None
    if isinstance(quoted_id, str):
        quoted_text = await db.scalar(
            select(Message.body).where(
                Message.wa_message_id == quoted_id, Message.seller_id == seller_id
            )
        )
        quoted_lead = await db.scalar(
            select(Lead)
            .join(Message, Message.lead_id == Lead.id)
            .where(Message.wa_message_id == quoted_id, Message.seller_id == seller_id)
        )
    # Buyers with a WhatsApp username may hide their number; the quoted message still tells us
    sender = message.get("from")
    phone = f"+{sender}" if isinstance(sender, str) and sender.isdigit() else None
    phone = phone or (quoted_lead.buyer_phone if quoted_lead else None)
    if phone is None:
        return None

    text = text_of(message)
    stop = is_stop(text)
    if stop:
        await db.execute(
            insert(DndSuppression)
            .values(phone=phone, seller_id=seller_id, reason=OPTED_OUT)
            .on_conflict_do_update(
                constraint="uq_dnd_suppression_phone_seller", set_={"reason": OPTED_OUT}
            )
        )

    same_buyer = Lead.buyer_phone == phone
    if quoted_lead:  # they may answer from a different number
        same_buyer |= Lead.buyer_phone == quoted_lead.buyer_phone
    # Lock in a fixed order. Every enquiry from this buyer to this seller is affected
    leads = (
        await db.scalars(
            select(Lead)
            .where(Lead.seller_id == seller_id, same_buyer)
            .order_by(Lead.id)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
    ).all()
    if not leads:
        return None  # someone writing to the seller's number who is not a lead

    lead_ids = [each.id for each in leads]
    waiting = await db.scalars(
        select(Quote.lead_id).where(Quote.lead_id.in_(lead_ids), Quote.status == "sent")
    )
    quote_waiting = set(waiting)

    unpaid = [] if stop else await unpaid_invoices(db, seller_id, lead_ids)
    planned = await db.scalars(
        select(Followup.invoice_id).where(
            Followup.lead_id.in_(lead_ids),
            Followup.invoice_id.is_not(None),
            Followup.status == "scheduled",
        )
    )
    payment_planned = bool(planned.first())
    if quoted_text and (one := meant(unpaid, quoted_text)):
        unpaid = [one]
    invoiced = {invoice.lead_id for invoice in unpaid}

    def relevance(lead: Lead) -> tuple:
        quoted = quoted_lead is not None and lead.id == quoted_lead.id
        contacted = lead.first_contacted_at is not None
        waiting = lead.id in quote_waiting or lead.id in invoiced
        return quoted, waiting, contacted, lead.created_at

    lead = max(leads, key=relevance)
    is_new = await db.scalar(
        insert(Message)
        .values(
            lead_id=lead.id,
            seller_id=seller_id,
            direction="in",
            channel="whatsapp",
            body=text,
            wa_message_id=message_id,
        )
        .on_conflict_do_nothing(index_elements=["wa_message_id"])
        .returning(Message.id)
    )
    if is_new is None:
        return None
    cancelled = await cancel_followups(db, lead_ids, "buyer_replied")
    to_quote = not stop and await mark_answered(db, lead_ids)
    first_answer = lead.first_reply_at is None
    lead.first_reply_at = lead.first_reply_at or func.now()
    if stop:
        lead.status = "lost" if lead.status != "won" else "won"
        await close_quotes(db, lead_ids, "buyer_opted_out")
    elif lead.status in ("new", "scored", "first_sent", "quote_sent", "lost", "spam"):
        if lead.status == "lost":  # they are back
            await reopen_quote(db, lead.id)
        lead.status = "replied"
    payload = {"type": message.get("type"), "stop": stop, "followups_cancelled": cancelled}
    payload["to_quote"] = to_quote
    tell = (first_answer or to_quote) and not stop
    if unpaid:
        payload["message_id"] = str(is_new)
        payload["invoices"] = [str(invoice.id) for invoice in unpaid]
        payload["tell"] = tell or payment_planned
    event = Event(seller_id=seller_id, lead_id=lead.id, type="wa_received", payload=payload)
    db.add(event)
    await db.flush()
    if unpaid:
        return "read_payment_reply", str(event.id)
    return ("alert_seller_of_reply", str(lead.id)) if tell else None


async def payment_reminder_failed(db: AsyncSession, message: Message, code: int | None) -> None:
    """It never arrived, so a payment after it does not count as recovered by us."""
    followup_id = await db.scalar(
        select(Event.payload["followup_id"].astext).where(
            Event.lead_id == message.lead_id,
            Event.type == "wa_sent",
            Event.payload["message_id"].astext == str(message.id),
        )
    )
    if followup_id is None:
        return
    failed = await db.execute(
        update(Followup)
        .where(Followup.id == UUID(followup_id), Followup.status == "sent")
        .values(status="failed", cancelled_reason=f"meta_{code}")
    )
    if failed.rowcount:
        ids = {"seller_id": message.seller_id, "lead_id": message.lead_id}
        payload = {"kind": message.template_name, "code": code}
        db.add(Event(**ids, type="wa_failed", payload=payload))


async def handle_failure(db: AsyncSession, seller_id: UUID, status: Json) -> None:
    """WhatsApp accepted a message but could not deliver it, so the buyer was not reached."""
    if status.get("status") != "failed" or not isinstance(status.get("id"), str):
        return
    message = await db.scalar(
        select(Message).where(Message.wa_message_id == status["id"], Message.seller_id == seller_id)
    )
    code = next((e.get("code") for e in dicts(status.get("errors"))), None)
    if message and message.template_name in PAY_STEPS:
        await payment_reminder_failed(db, message, code)
    if message is None or message.template_name not in ("first_reply", "first_reply_price"):
        return
    lead = await db.scalar(
        select(Lead).where(Lead.id == message.lead_id).with_for_update(key_share=True)
    )
    failed = await db.execute(
        update(Followup)
        .where(
            Followup.lead_id == lead.id, Followup.kind == "first_reply", Followup.status == "sent"
        )
        .values(status="failed", cancelled_reason=f"meta_{code}")
    )
    if not failed.rowcount:
        return  # already handled
    await cancel_followups(db, [lead.id], "undeliverable")
    if lead.first_reply_at is None:
        lead.first_contacted_at = None  # show it to the seller as untouched
        if lead.status == "first_sent":
            lead.status = "new" if lead.score is None else "scored"
    payload = {"kind": "first_reply", "code": code}
    db.add(Event(seller_id=seller_id, lead_id=lead.id, type="wa_failed", payload=payload))


async def handle_template(db: AsyncSession, field: str, value: Json) -> None:
    changes = {}
    if field == "message_template_status_update":
        event = value.get("event")
        if event in APPROVED_AGAIN:
            changes["status"] = "APPROVED"
        elif event in UNUSABLE:
            changes["status"] = event
    # Without previous_category it is only advance notice of a change
    elif value.get("previous_category") and isinstance(value.get("new_category"), str):
        changes["category"] = value["new_category"].upper()
    if changes:
        await db.execute(
            update(WaTemplate)
            .where(WaTemplate.meta_id == str(value.get("message_template_id")))
            .values(**changes, updated_at=func.now())
        )


# After these, we may have lost access to the seller's WhatsApp
ACCESS_CHANGED = {
    "PARTNER_REMOVED", "PARTNER_APP_UNINSTALLED", "ACCOUNT_OFFBOARDED", "ACCOUNT_DELETED",
}  # fmt: skip


async def sellers_to_check(db: AsyncSession, entry: Json, value: Json) -> list[Job]:
    """Old deliveries may arrive after the seller has connected again, so the worker checks."""
    if value.get("event") not in ACCESS_CHANGED:
        return []
    info = value.get("waba_info")
    waba_id = info.get("waba_id") if isinstance(info, dict) else None
    waba_id = str(waba_id or entry.get("id"))
    sellers = await db.execute(
        select(Seller.id, Seller.wa_waba_id).where(Seller.wa_waba_id.is_not(None))
    )
    # Encryption gives another text each time, so the database cannot compare them
    return [("check_whatsapp", str(id)) for id, stored in sellers if decrypt(stored) == waba_id]


async def handle_own_message(db: AsyncSession, seller_id: UUID, message: Json) -> None:
    """The seller wrote to a buyer in the WhatsApp Business app, so the lead is not untouched.

    What they wrote is not stored.
    """
    to, sent = message.get("to"), str(message.get("timestamp"))
    if not isinstance(to, str) or not to.isdigit() or not re.fullmatch(r"[0-9]{9,11}", sent):
        return
    leads = await db.scalars(
        select(Lead)
        .where(
            Lead.seller_id == seller_id,
            Lead.buyer_phone == f"+{to}",
            Lead.status.not_in(("won", "lost", "spam")),
        )
        .order_by(Lead.id)
        .with_for_update(key_share=True)
    )
    for lead in leads.all():
        last = await db.scalar(
            select(Event).where(Event.lead_id == lead.id).order_by(Event.id.desc()).limit(1)
        )
        # One entry is enough for several messages, and a repeated delivery is older
        if last and (last.type == "seller_contacted" or last.created_at.timestamp() > int(sent)):
            continue
        lead.first_contacted_at = lead.first_contacted_at or func.now()
        if lead.status in ("new", "scored"):
            lead.status = "first_sent"
        payload = {"via": "whatsapp", "app": True}
        db.add(
            Event(seller_id=seller_id, lead_id=lead.id, type="seller_contacted", payload=payload)
        )


async def handle_webhook(sessionmaker: async_sessionmaker[AsyncSession], data: Any) -> list[Job]:
    """Commits after each item, so one retry does not have to redo everything.

    Returns what the worker should do next.
    """
    jobs: list[Job] = []
    entries = dicts(data.get("entry")) if isinstance(data, dict) else []
    for entry, change in ((e, c) for e in entries for c in dicts(e.get("changes"))):
        field, value = change.get("field"), change.get("value")
        if not isinstance(value, dict):
            continue
        async with sessionmaker() as db:
            if field in ("message_template_status_update", "template_category_update"):
                await handle_template(db, field, value)
                await db.commit()
            elif field == "account_update":
                jobs += await sellers_to_check(db, entry, value)
            elif field in ("messages", "smb_message_echoes") and isinstance(
                value.get("metadata"), dict
            ):
                phone_id = str(value["metadata"].get("phone_number_id"))
                seller_id = await db.scalar(select(Seller.id).where(Seller.wa_phone_id == phone_id))
                if seller_id is None:
                    continue
                for message in dicts(value.get("message_echoes")):
                    await handle_own_message(db, seller_id, message)
                    await db.commit()
                for message in dicts(value.get("messages")):
                    job = await handle_reply(db, seller_id, message)
                    await db.commit()
                    if job:
                        jobs.append(job)
                for status in dicts(value.get("statuses")):
                    await handle_failure(db, seller_id, status)
                    await db.commit()
    return jobs
