"""Delete one buyer's details for every seller, when the buyer asks LeadLocker for it.

docker compose exec api python -m app.delete_buyer +919812345678
"""

import asyncio
import sys

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import get_settings
from app.db import make_engine, make_sessionmaker
from app.models import Lead
from app.schemas import indian_mobile
from app.services.privacy import Busy, erase_buyer


async def delete_everywhere(sessionmaker: async_sessionmaker[AsyncSession], phone: str) -> int:
    """Returns how many enquiries were deleted."""
    async with sessionmaker() as db:
        sellers = set(await db.scalars(select(Lead.seller_id).where(Lead.buyer_phone == phone)))
    deleted = 0
    for seller_id in sellers:
        async with sessionmaker() as db:
            lead = await db.scalar(
                select(Lead).where(Lead.seller_id == seller_id, Lead.buyer_phone == phone).limit(1)
            )
            if lead:
                deleted += await erase_buyer(db, lead)
                await db.commit()
    return deleted


async def main(phone: str) -> None:
    engine = make_engine(get_settings().database_url)
    try:
        print(f"Deleted enquiries: {await delete_everywhere(make_sessionmaker(engine), phone)}")
    except Busy:
        raise SystemExit("A message to this buyer is going out. Try again in 10 minutes") from None
    finally:
        await engine.dispose()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    try:
        number = indian_mobile(sys.argv[1])
    except ValueError:
        raise SystemExit("This is not an Indian mobile number") from None
    asyncio.run(main(number))
