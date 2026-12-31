"""Tests use their own database and Redis number, never the development data."""

import asyncio
import os
import subprocess
import tempfile
from datetime import datetime

import asyncpg
import httpx
import pytest
from sqlalchemy import text

# Tests run in several processes at once; each gets its own database
PROCESS = int(os.environ.get("PYTEST_XDIST_WORKER", "gw0").removeprefix("gw")) + 1
TEST_DB = f"leadlocker_test_{PROCESS}"
# The one the running worker listens to. Kept in the environment because the test
# processes inherit REDIS_URL after it was changed below
LIVE_REDIS_URL = os.environ.setdefault("LIVE_REDIS_URL", os.environ["REDIS_URL"])
SERVER = os.environ["DATABASE_URL"].rsplit("/", 1)[0]
os.environ["DATABASE_URL"] = f"{SERVER}/{TEST_DB}"
os.environ["REDIS_URL"] = LIVE_REDIS_URL.rsplit("/", 1)[0] + f"/{PROCESS}"
os.environ["PUBLIC_BASE_URL"] = "https://app.example.com"
os.environ["WHATSAPP_BACKEND"] = "mock"
os.environ["VOICE_BACKEND"] = "mock"
os.environ["UPLOADS_DIR"] = tempfile.mkdtemp()
os.environ["META_APP_ID"] = "123"
os.environ["META_APP_SECRET"] = "test-app-secret"
os.environ["META_VERIFY_TOKEN"] = "test-verify-token"

from app.main import app  # noqa: E402  must see the variables above
from app.services import guards  # noqa: E402

SIGNUP = {
    "email": "Asha@Example.com",
    "password": "correct horse",
    "company_name": "Asha Chemicals",
    "phone": "098250 12345",
    "category": "chemicals",
    "city": "Vadodara",
}


@pytest.fixture(scope="session", autouse=True)
def database():
    async def recreate() -> None:
        connection = await asyncpg.connect(SERVER.replace("+asyncpg", "") + "/postgres")
        await connection.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        await connection.execute(f"CREATE DATABASE {TEST_DB}")
        # Thrown away afterwards, so there is no need to wait for the disk after each commit
        await connection.execute(f"ALTER DATABASE {TEST_DB} SET synchronous_commit = off")
        await connection.close()

    asyncio.run(recreate())
    subprocess.run(["alembic", "upgrade", "head"], check=True)


@pytest.fixture(autouse=True)
def noon(monkeypatch):
    """Reminders wait at night, so tests must not depend on when they run."""
    clock = {"hour": 12}

    def now():
        return datetime.now(guards.IST).replace(hour=clock["hour"], minute=0)

    monkeypatch.setattr(guards, "now_in_india", now)
    return clock


@pytest.fixture
async def client():
    async with app.router.lifespan_context(app):
        async with app.state.sessionmaker() as db:
            await db.execute(text("DELETE FROM sellers"))  # other tables cascade
            await db.execute(text("DELETE FROM events"))
            await db.execute(text("DELETE FROM dnd_suppression"))
            await db.commit()
        await app.state.redis.flushdb()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="https://test") as c:
            yield c


@pytest.fixture
async def seller(client):
    """A client that is signed up and logged in."""
    assert (await client.post("/auth/signup", json=SIGNUP)).status_code == 204
    return client
