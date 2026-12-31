"""Allow or stop AI calls for one seller. Off for everyone until the DLT registration is done.

docker compose exec api python -m app.voice_access seller@example.com on
"""

import asyncio
import sys

from sqlalchemy import select, update

from app.config import get_settings
from app.db import make_engine, make_sessionmaker
from app.models import Event, Seller, SellerSettings


async def main(email: str, on: bool) -> None:
    settings = get_settings()
    if on and settings.voice_backend == "disabled":
        raise SystemExit("Calls are switched off for the whole system (VOICE_BACKEND=disabled)")
    engine = make_engine(settings.database_url)
    async with make_sessionmaker(engine)() as db:
        seller_id = await db.scalar(select(Seller.id).where(Seller.email == email.lower()))
        if seller_id:
            await db.execute(
                update(SellerSettings)
                .where(SellerSettings.seller_id == seller_id)
                .values(voice_enabled=on)
            )
            db.add(Event(seller_id=seller_id, type="voice_access", payload={"on": on}))
            await db.commit()
    await engine.dispose()
    if seller_id is None:
        raise SystemExit("No seller with this email")
    print(f"AI calls are {'on' if on else 'off'} for this seller")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[2] not in ("on", "off"):
        raise SystemExit(__doc__)
    asyncio.run(main(sys.argv[1], sys.argv[2] == "on"))
