"""See whether AI calls can go out, stop all of them, or allow them again.

docker compose exec api python -m app.calls_lock status
docker compose exec api python -m app.calls_lock stop
docker compose exec api python -m app.calls_lock resume
"""

import asyncio
import sys

from app.config import get_settings
from app.db import make_engine, make_sessionmaker
from app.models import Event
from app.services.call_lock import REASONS, open_to_buyers, stop_calls, stopped_because
from app.services.sarvam import SarvamVoice
from app.services.voice import VoiceError


async def main(action: str) -> None:
    settings = get_settings()
    engine = make_engine(settings.database_url)
    async with make_sessionmaker(engine)() as db:
        if action == "stop":
            await stop_calls(db, "owner")
        elif action == "resume" and await stopped_because(db):
            db.add(Event(type="calls_resumed", payload={}))
        await db.commit()
        reason = await stopped_because(db)
    await engine.dispose()
    print(f"Provider: {settings.voice_backend}")
    if settings.voice_backend == "sarvam":
        voice = SarvamVoice(settings)
        try:
            await voice.check()
            print("Sarvam: the key and the IDs work")
        except VoiceError as exc:
            print(f"Sarvam: something is wrong with the key or the IDs ({exc})")
        finally:
            await voice.close()
        print(f"Declared to the phone operator: {settings.voice_declared_on or 'no'}")
        print(f"Test numbers: {len(settings.test_numbers)}")
    if reason:
        print(f"Calls are STOPPED. {REASONS.get(reason, reason)}")
    elif settings.voice_backend == "mock":
        print("Calls are simulated. Nobody is phoned")
    elif open_to_buyers(settings):
        print("Calls can go out to buyers")
    elif settings.voice_backend == "sarvam":
        print("Calls are locked: only the test numbers can be phoned")
    else:
        print("Calls are switched off")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("status", "stop", "resume"):
        raise SystemExit(__doc__)
    asyncio.run(main(sys.argv[1]))
