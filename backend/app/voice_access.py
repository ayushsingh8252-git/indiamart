"""Switch AI calls on or off for one seller, like the switch on their Calls page.

docker compose exec api python -m app.voice_access seller@example.com on
"""

import asyncio
import sys

from sqlalchemy import select

from app.config import get_settings
from app.db import make_engine, make_sessionmaker
from app.models import Seller
from app.services.calls import switch_calls


async def main(email: str, on: bool) -> None:
    settings = get_settings()
    if on and settings.voice_backend == "disabled":
        raise SystemExit("Calls are switched off for the whole system (VOICE_BACKEND=disabled)")
    engine = make_engine(settings.database_url)
    async with make_sessionmaker(engine)() as db:
        seller_id = await db.scalar(select(Seller.id).where(Seller.email == email.lower()))
        if seller_id:
            await switch_calls(db, seller_id, on, "owner")
            await db.commit()
    await engine.dispose()
    if seller_id is None:
        raise SystemExit("No seller with this email")
    print(f"AI calls are {'on' if on else 'off'} for this seller")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[2] not in ("on", "off"):
        raise SystemExit(__doc__)
    asyncio.run(main(sys.argv[1], sys.argv[2] == "on"))
