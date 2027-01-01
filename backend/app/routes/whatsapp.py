import hashlib
import hmac
import json
import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse
from redis.exceptions import RedisError
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from app.config import Settings
from app.deps import Config, CurrentSeller, Db, Queue, limit_attempts
from app.models import Event, Followup, Seller, UsageMonthly, WaTemplate
from app.routes.seller import finish_step
from app.schemas import WhatsAppAccountIn, WhatsAppSignupIn, indian_mobile
from app.security import encrypt
from app.services.guards import MONTHLY_BUDGET, this_month
from app.services.inbound import handle_webhook
from app.services.templates import TEMPLATES
from app.services.today import card_state
from app.services.whatsapp import WRONG_PIN, Account, WhatsAppError, pin_for

router = APIRouter()
log = logging.getLogger("uvicorn.error")
MAX_BYTES = 4 * 1024 * 1024  # Meta sends up to 3 MB


@router.get("/webhooks/whatsapp")
async def confirm_address(request: Request, config: Config) -> PlainTextResponse:
    """Meta calls this once, when the address is entered in its settings."""
    query = request.query_params
    given, expected = query.get("hub.verify_token", ""), config.meta_verify_token
    if (
        query.get("hub.mode") != "subscribe"
        or not expected
        or not hmac.compare_digest(given.encode(), expected.encode())
    ):
        raise HTTPException(403, "wrong_token")
    return PlainTextResponse(query.get("hub.challenge", ""))


@router.post("/webhooks/whatsapp")
async def receive(request: Request, config: Config, redis: Queue) -> dict[str, str]:
    """Handled before answering: if anything fails, Meta gets an error and sends it again."""
    if not config.app_secret:
        raise HTTPException(503, "not_set_up")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BYTES:
            raise HTTPException(413, "too_big")
    expected = "sha256=" + hmac.new(config.app_secret.encode(), body, hashlib.sha256).hexdigest()
    given = request.headers.get("x-hub-signature-256", "")
    if not hmac.compare_digest(given.encode(), expected.encode()):
        raise HTTPException(401, "bad_signature")
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        log.warning("Signed WhatsApp webhook was not JSON")
        return {"status": "ignored"}
    for job in await handle_webhook(request.app.state.sessionmaker, data):
        try:
            await redis.enqueue_job(*job)
        except (RedisError, OSError):
            log.warning("Follow-up work not queued; the regular check will do it")
    return {"status": "ok"}


@router.post("/onboarding/wa/connect", status_code=204)
async def connect_whatsapp(
    data: WhatsAppAccountIn, request: Request, seller: CurrentSeller, db: Db, redis: Queue
) -> None:
    await limit_attempts(redis, f"limit:wa:{seller.id}", 10, 15 * 60)
    account = Account(data.wa_phone_id, data.wa_waba_id, data.wa_token)
    try:
        number = await request.app.state.whatsapp.connect(account)
    except WhatsAppError as exc:
        log.info("WhatsApp details rejected: %s", exc)
        raise HTTPException(400, "wa_try_again" if exc.retry else "wa_rejected") from None
    set_number(seller, number)
    await save_account(db, redis, seller, account, "details")


@router.post("/onboarding/wa/signup", status_code=204)
async def sign_up_whatsapp(
    data: WhatsAppSignupIn,
    request: Request,
    seller: CurrentSeller,
    db: Db,
    redis: Queue,
    config: Config,
) -> None:
    """The seller has finished Meta's window. Its code works once, for 5 minutes."""
    await limit_attempts(redis, f"limit:wa:{seller.id}", 10, 15 * 60)
    pin = pin_for(config.fernet_key, data.phone_id)
    try:
        account, number = await request.app.state.whatsapp.sign_up(
            data.code, data.phone_id, data.waba_ids, pin
        )
    except WhatsAppError as exc:
        log.warning("WhatsApp signup of seller %s failed: %s", seller.id, exc)
        reason = "wa_pin" if exc.code == WRONG_PIN else "wa_signup_failed"
        raise HTTPException(400, reason) from None
    set_number(seller, number)
    await save_account(db, redis, seller, account, "signup")


def set_number(seller: Seller, number: str) -> None:
    try:
        seller.wa_number = indian_mobile(number)
    except ValueError:
        seller.wa_number = number


async def save_account(db: Db, redis: Queue, seller: Seller, account: Account, by: str) -> None:
    seller.wa_phone_id = account.phone_id
    seller.wa_waba_id = encrypt(account.waba_id)
    seller.wa_token = encrypt(account.token)
    finish_step(seller, "wa")
    seller_id = seller.id
    try:
        await db.flush()
    except IntegrityError:
        raise HTTPException(409, "wa_taken") from None
    db.add(Event(seller_id=seller_id, type="wa_connected", payload={"by": by}))
    await db.execute(delete(WaTemplate).where(WaTemplate.seller_id == seller_id))
    # Messages that waited for this can go out now
    await db.execute(
        update(Followup)
        .where(
            Followup.seller_id == seller_id,
            Followup.status == "scheduled",
            Followup.kind == "first_reply",
        )
        .values(due_at=func.now())
    )
    await db.commit()
    try:
        await redis.delete(f"alerting:expired:{seller_id}")
        await redis.enqueue_job("sync_seller_templates", str(seller_id))
    except (RedisError, OSError):
        log.warning("Template set-up not queued; the regular check will do it")


def signup_button(config: Settings) -> dict | None:
    """What the page needs to open Meta's window. None of this is secret."""
    simulated = config.whatsapp_backend == "mock"
    if not simulated and not (config.whatsapp_backend == "meta" and config.meta_signup_config_id):
        return None
    return {
        "app_id": config.meta_app_id,
        "config_id": config.meta_signup_config_id,
        "version": config.meta_graph_version,
        "simulated": simulated,
    }


@router.get("/whatsapp")
async def whatsapp_status(seller: CurrentSeller, db: Db, redis: Queue, config: Config) -> dict:
    rows = await db.execute(
        select(WaTemplate.name, WaTemplate.status, WaTemplate.category).where(
            WaTemplate.seller_id == seller.id
        )
    )
    known = {row.name: row for row in rows}
    usage = await db.get(UsageMonthly, (seller.id, this_month(), "whatsapp"))
    return {
        "connected": seller.wa_token is not None,
        "expired": bool(await redis.exists(f"alerting:expired:{seller.id}")),
        "card": await card_state(db, seller.id),
        "signup": signup_button(config),
        "templates": [
            {
                "name": name,
                "status": known[name].status if name in known else "PENDING",
                "category": known[name].category if name in known else None,
            }
            for name in TEMPLATES
        ],
        "spent_rupees": float(usage.cost_rupees) if usage else 0,
        "budget_rupees": float(MONTHLY_BUDGET),
    }
