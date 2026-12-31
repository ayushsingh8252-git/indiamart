"""Turns a saved IndiaMART payload into a lead.

Format: https://help.indiamart.com/knowledge-base/integration-of-indiamarts-lead-manager-crm-push-api-with-third-party-crms-real-time-push-of-leads
"""  # noqa: E501

import json
import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, Followup, Lead, WebhookInbox
from app.schemas import indian_mobile

CATALOGUE_VIEW = "BIZ"


class BadPayload(Exception):
    """The message is a fixed code, never text from the payload."""


def clean(value: Any) -> str | None:
    """Text that PostgreSQL can store, or None if there is nothing useful."""
    if value is None or isinstance(value, dict | list | bool):
        return None
    return str(value).replace("\x00", "").encode("utf-8", "replace").decode().strip() or None


def normal_phone(value: str | None) -> str | None:
    """One spelling per number, so that repeat buyers and replies can be matched."""
    if value is None:
        return None
    try:
        return indian_mobile(value)
    except ValueError:
        digits = re.sub(r"[^0-9]", "", value)
        return f"+{digits}" if value.startswith("+") and digits else digits or None


def parse_lead(raw: str) -> tuple[dict[str, str | None], dict[str, str | None]]:
    """Returns the lead's columns and the details for the activity log."""
    try:
        data = json.loads(raw, strict=False)  # tolerate line breaks inside strings
    except (ValueError, RecursionError):
        raise BadPayload("not_json") from None
    response = data.get("RESPONSE") if isinstance(data, dict) else None
    if not isinstance(response, dict):
        raise BadPayload("no_lead")

    def first(*names: str) -> str | None:
        return next((v for name in names if (v := clean(response.get(name)))), None)

    lead_id = first("UNIQUE_QUERY_ID")
    if lead_id is None:
        raise BadPayload("no_lead_id")
    lead = {
        "im_lead_id": lead_id,
        "buyer_name": first("SENDER_NAME"),
        "buyer_phone": normal_phone(first("SENDER_MOBILE", "SENDER_MOBILE_ALT")),
        "buyer_email": first("SENDER_EMAIL", "SENDER_EMAIL_ALT"),
        "buyer_city": first("SENDER_CITY"),
        "buyer_state": first("SENDER_STATE"),
        "query_type": first("QUERY_TYPE"),
        "requirement_text": first("QUERY_MESSAGE", "SUBJECT"),
        "product_asked": first("QUERY_PRODUCT_NAME", "QUERY_MCAT_NAME"),
    }
    return lead, {"query_type": first("QUERY_TYPE"), "query_time": first("QUERY_TIME")}


async def process_payload(db: AsyncSession, inbox_id: UUID) -> UUID | None:
    """Returns the first reply to send now, if any.

    Safe to run twice: the row is locked, and a finished row is skipped.
    """
    first_reply = None
    inbox = await db.scalar(
        select(WebhookInbox)
        .where(WebhookInbox.id == inbox_id, WebhookInbox.processed_at.is_(None))
        .with_for_update(skip_locked=True)
    )
    if inbox is None:
        return None
    inbox.processed_at = datetime.now(UTC)
    try:
        lead, details = parse_lead(inbox.raw)
    except BadPayload as exc:
        inbox.error = str(exc)
        payload = {"reason": inbox.error, "inbox_id": str(inbox.id)}
        db.add(Event(seller_id=inbox.seller_id, type="webhook_error", payload=payload))
    else:
        lead_id = await db.scalar(
            insert(Lead)
            .values(seller_id=inbox.seller_id, **lead)
            .on_conflict_do_nothing(constraint="uq_leads_seller_im_lead")
            .returning(Lead.id)
        )
        if lead_id is not None:  # None means IndiaMART sent this lead before
            db.add(
                Event(
                    seller_id=inbox.seller_id,
                    lead_id=lead_id,
                    type="lead_received",
                    payload=details,
                )
            )
            if lead["query_type"] == CATALOGUE_VIEW:
                # They only looked at the catalogue, so "your enquiry" would be untrue
                event, payload = "followup_skipped", {"reason": "catalogue_view"}
            else:
                first_reply = Followup(
                    lead_id=lead_id,
                    seller_id=inbox.seller_id,
                    kind="first_reply",
                    due_at=func.now(),
                )
                db.add(first_reply)
                event, payload = "followup_scheduled", {"kind": "first_reply"}
            db.add(Event(seller_id=inbox.seller_id, lead_id=lead_id, type=event, payload=payload))
    await db.commit()
    return first_reply.id if first_reply else None
