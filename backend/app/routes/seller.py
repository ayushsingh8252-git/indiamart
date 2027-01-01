import logging
from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter
from redis.exceptions import RedisError
from sqlalchemy import func, select

from app.deps import Config, CurrentSeller, Db, Queue
from app.models import Event, Seller, WebhookInbox
from app.schemas import CatalogueIn, SellerOut, WhatsAppIn
from app.services import privacy
from app.services.guards import IST

router = APIRouter()
log = logging.getLogger("uvicorn.error")
STEPS = ["im", "wa", "catalogue", "done"]


class MeOut(SellerOut):
    indiamart_url: str
    deletes_on: date | None  # only while the account is being closed


def finish_step(seller: Seller, step: str) -> None:
    """Move past a step. Editing an earlier step never moves the seller back."""
    done = STEPS.index(step) + 1
    seller.onboarding_step = STEPS[max(done, STEPS.index(seller.onboarding_step))]


@router.get("/me")
async def me(seller: CurrentSeller, config: Config) -> MeOut:
    base = config.public_base_url.rstrip("/")
    deletes_at = privacy.deletes_at(seller)
    return MeOut(
        **SellerOut.model_validate(seller).model_dump(),
        indiamart_url=f"{base}/webhooks/indiamart/{seller.indiamart_webhook_secret}",
        deletes_on=deletes_at.astimezone(IST).date() if deletes_at else None,
    )


@router.get("/onboarding/im/status")
async def indiamart_status(seller: CurrentSeller, db: Db) -> dict[str, bool]:
    """Anything IndiaMART sent in the last 10 minutes counts, even a test or a repeated lead.
    The seller sends it from IndiaMART's page and then has to find the way back to ours."""
    recent = select(WebhookInbox.id).where(
        WebhookInbox.seller_id == seller.id,
        WebhookInbox.received_at > func.now() - timedelta(minutes=10),
    )
    return {"connected": bool(await db.scalar(select(recent.exists())))}


@router.post("/onboarding/wa", status_code=204)
async def save_whatsapp(data: WhatsAppIn, seller: CurrentSeller, db: Db, redis: Queue) -> None:
    """The seller only gives the number. LeadLocker's owner is told, and connects it."""
    ask = seller.wa_token is None and seller.wa_number != data.wa_number
    seller.wa_number = data.wa_number
    finish_step(seller, "wa")
    if ask:
        db.add(Event(seller_id=seller.id, type="wa_setup_requested"))
    seller_id = seller.id
    await db.commit()
    if ask:
        try:
            await redis.enqueue_job("tell_owner_of_setup", str(seller_id))
        except (RedisError, OSError):
            log.warning("Seller %s waits for WhatsApp to be connected", seller_id)


@router.post("/onboarding/catalogue", status_code=204)
async def save_catalogue(data: CatalogueIn, seller: CurrentSeller, db: Db) -> None:
    seller.catalogue_text = data.catalogue_text
    seller.delivery_states = data.delivery_states
    seller.min_order_value = data.min_order_value
    seller.category = data.category or seller.category
    finish_step(seller, "catalogue")
    await db.commit()


@router.post("/onboarding/{step}/next", status_code=204)
async def next_step(step: Literal["im", "wa", "catalogue"], seller: CurrentSeller, db: Db) -> None:
    """Continue without saving anything: "Skip for now", or a step with nothing to fill in."""
    finish_step(seller, step)
    await db.commit()
