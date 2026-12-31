"""Make a lead's planned AI call now, instead of waiting.

With VOICE_BACKEND=mock nobody is phoned. With "sarvam" this really calls, so it only accepts
the numbers in VOICE_TEST_NUMBERS.

docker compose exec api python -m app.dev_call +915550100114

All rules still apply, so it only works from 10:00 to 19:00 and once per lead.
"""

import asyncio
import sys

from sqlalchemy import func, select, update

from app.config import get_settings
from app.db import make_engine, make_sessionmaker
from app.models import Followup, Lead
from app.services.guards import VOICE_CALL


async def main(phone: str) -> None:
    settings = get_settings()
    real = settings.voice_backend == "sarvam" and phone in settings.test_numbers
    if settings.voice_backend != "mock" and not real:
        raise SystemExit("With a real provider, only numbers in VOICE_TEST_NUMBERS can be called")
    engine = make_engine(settings.database_url)
    async with make_sessionmaker(engine)() as db:
        planned = await db.scalar(
            select(Followup.id)
            .join(Lead, Lead.id == Followup.lead_id)
            .where(
                Lead.buyer_phone == phone,
                Followup.kind == VOICE_CALL,
                Followup.status == "scheduled",
            )
        )
        if planned:
            await db.execute(
                update(Followup).where(Followup.id == planned).values(due_at=func.now())
            )
            await db.commit()
    await engine.dispose()
    if planned is None:
        raise SystemExit("No call is planned for this number")
    print("The worker makes the call within a minute")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    asyncio.run(main(sys.argv[1]))
