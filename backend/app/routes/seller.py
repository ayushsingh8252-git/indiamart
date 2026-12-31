from typing import Literal

from fastapi import APIRouter

from app.deps import Config, CurrentSeller, Db
from app.models import Seller
from app.schemas import CatalogueIn, SellerOut, WhatsAppIn

router = APIRouter()
STEPS = ["im", "wa", "catalogue", "done"]


class MeOut(SellerOut):
    indiamart_url: str


def finish_step(seller: Seller, step: str) -> None:
    """Move past a step. Editing an earlier step never moves the seller back."""
    done = STEPS.index(step) + 1
    seller.onboarding_step = STEPS[max(done, STEPS.index(seller.onboarding_step))]


@router.get("/me")
async def me(seller: CurrentSeller, config: Config) -> MeOut:
    base = config.public_base_url.rstrip("/")
    return MeOut(
        **SellerOut.model_validate(seller).model_dump(),
        indiamart_url=f"{base}/webhooks/indiamart/{seller.indiamart_webhook_secret}",
    )


@router.post("/onboarding/wa", status_code=204)
async def save_whatsapp(data: WhatsAppIn, seller: CurrentSeller, db: Db) -> None:
    seller.wa_number = data.wa_number
    finish_step(seller, "wa")
    await db.commit()


@router.post("/onboarding/catalogue", status_code=204)
async def save_catalogue(data: CatalogueIn, seller: CurrentSeller, db: Db) -> None:
    seller.catalogue_text = data.catalogue_text
    seller.delivery_states = data.delivery_states
    seller.min_order_value = data.min_order_value
    finish_step(seller, "catalogue")
    await db.commit()


@router.post("/onboarding/{step}/next", status_code=204)
async def next_step(step: Literal["im", "wa", "catalogue"], seller: CurrentSeller, db: Db) -> None:
    """Continue without saving anything: "Skip for now", or a step with nothing to fill in."""
    finish_step(seller, step)
    await db.commit()
