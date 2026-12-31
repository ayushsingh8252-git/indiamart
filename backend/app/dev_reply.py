"""Pretend a buyer replied on WhatsApp. Only works with WHATSAPP_BACKEND=mock.

docker compose exec api python -m app.dev_reply +919999999999 "Yes, need 500 kg"
"""

import asyncio
import hashlib
import hmac
import json
import sys
import uuid

import httpx
from sqlalchemy import select

from app.config import get_settings
from app.db import make_engine, make_sessionmaker
from app.models import Lead, Seller


async def main(phone: str, text: str) -> None:
    settings = get_settings()
    if settings.whatsapp_backend != "mock":
        raise SystemExit("This only works with WHATSAPP_BACKEND=mock")
    engine = make_engine(settings.database_url)
    async with make_sessionmaker(engine)() as db:
        phone_id = await db.scalar(
            select(Seller.wa_phone_id)
            .join(Lead, Lead.seller_id == Seller.id)
            .where(Lead.buyer_phone == phone, Seller.wa_phone_id.is_not(None))
            .order_by(Lead.created_at.desc())
        )
    await engine.dispose()
    if phone_id is None:
        raise SystemExit("No seller with WhatsApp set up has a lead with this number")
    message = {
        "from": phone.removeprefix("+"),
        "id": f"mock.{uuid.uuid4().hex}",
        "type": "text",
        "text": {"body": text},
    }
    value = {"metadata": {"phone_number_id": phone_id}, "messages": [message]}
    body = json.dumps({"entry": [{"changes": [{"field": "messages", "value": value}]}]}).encode()
    signature = hmac.new(settings.app_secret.encode(), body, hashlib.sha256).hexdigest()
    async with httpx.AsyncClient() as http:
        response = await http.post(
            "http://127.0.0.1:8000/webhooks/whatsapp",
            content=body,
            headers={"x-hub-signature-256": f"sha256={signature}"},
        )
    print(response.status_code, response.text)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    asyncio.run(main(sys.argv[1], sys.argv[2]))
