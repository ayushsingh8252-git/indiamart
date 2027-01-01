import asyncio
import hmac
import json
import logging
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.config import get_settings
from app.models import Event, Seller, WebhookInbox
from app.services.calls import finish_call, report_token
from app.services.voice import VoiceError, make_voice

router = APIRouter(prefix="/webhooks")
log = logging.getLogger("uvicorn.error")

MAX_BYTES = 256 * 1024
# Together these keep the answer under IndiaMART's 2 seconds
SAVE_TIMEOUT_SECONDS = 1.2
QUEUE_TIMEOUT_SECONDS = 0.4


async def read_body(request: Request) -> str | None:
    """None if the body is larger than any real lead."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BYTES:
            return None
    return body.decode("utf-8-sig", "replace").replace("\x00", "")


async def save(request: Request, secret: str, raw: str | None) -> UUID | None:
    async with request.app.state.sessionmaker() as db:
        seller = await db.scalar(select(Seller).where(Seller.indiamart_webhook_secret == secret))
        if seller is None:
            raise HTTPException(404, "unknown_address")
        seller_id = seller.id
        if seller.deletion_requested_at:  # nothing new is stored; IndiaMART still has the lead
            reason = {"reason": "account_closing"}
            db.add(Event(seller_id=seller_id, type="lead_not_stored", payload=reason))
            await db.commit()
            return None
        if raw is None:
            db.add(Event(seller_id=seller_id, type="webhook_error", payload={"reason": "too_big"}))
            await db.commit()
            return None
        inbox = WebhookInbox(seller_id=seller_id, raw=raw)
        db.add(inbox)
        await db.commit()
        return inbox.id


@router.post("/indiamart/{secret}")
async def receive_indiamart_lead(secret: str, request: Request) -> dict[str, str]:
    """Save, answer, and leave the work to the worker.

    IndiaMART switches the feed off after 48 hours of failures, so a payload we cannot
    understand still gets a 200. Only a lead we failed to save gets a 503, so it is sent again.
    """
    raw = await read_body(request)
    try:
        inbox_id = await asyncio.wait_for(save(request, secret, raw), SAVE_TIMEOUT_SECONDS)
    except (TimeoutError, SQLAlchemyError, OSError) as exc:
        log.error("Could not save an IndiaMART lead: %s", type(exc).__name__)
        raise HTTPException(503, "try_again") from None
    if inbox_id:
        try:
            await asyncio.wait_for(
                request.app.state.redis.enqueue_job("process_lead", str(inbox_id)),
                QUEUE_TIMEOUT_SECONDS,
            )
        except (TimeoutError, RedisError, OSError) as exc:
            # The lead is saved; process_missed_leads picks it up within a minute or two
            log.warning("Lead saved but not queued: %s", type(exc).__name__)
    return {"status": "ok"}


@router.post("/voice/{call_id}/{token}")
async def receive_call_result(call_id: UUID, token: str, request: Request) -> dict[str, str]:
    """How a call ended. The same result may arrive twice; the second one changes nothing."""
    settings, state = get_settings(), request.app.state
    if not hmac.compare_digest(token.encode(), report_token(settings.jwt_secret, call_id).encode()):
        raise HTTPException(401, "bad_signature")
    voice = make_voice(settings)
    if voice is None:
        raise HTTPException(404, "unknown_address")
    await voice.close()  # only used to read the report
    raw = await read_body(request)
    try:
        report = json.loads(raw or "")
        if not isinstance(report, dict):
            raise VoiceError("not an object")
        result = voice.read_report(report)
    except (ValueError, RecursionError, VoiceError) as exc:
        log.error("Unreadable result for call %s: %s", call_id, type(exc).__name__)
        raise HTTPException(422, "unreadable") from None
    called = await finish_call(state.sessionmaker, voice, call_id, result)
    if called:
        try:
            if called.stopped:
                await state.redis.enqueue_job("tell_owner_calls_stopped")
            if called.call_id:
                await state.redis.enqueue_job("read_call", str(called.call_id))
        except (RedisError, OSError) as exc:
            # The seller is still told: queue_missed_alerts looks for ended calls
            log.warning("Call saved but not queued: %s", type(exc).__name__)
    return {"status": "ok"}
