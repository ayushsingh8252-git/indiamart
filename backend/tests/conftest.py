"""Tests use their own database and Redis number, never the development data."""

import asyncio
import os
import subprocess

import asyncpg
import httpx
import pytest
from sqlalchemy import text

TEST_DB = "leadlocker_test"
LIVE_REDIS_URL = os.environ["REDIS_URL"]  # the one the running worker listens to
SERVER = os.environ["DATABASE_URL"].rsplit("/", 1)[0]
os.environ["DATABASE_URL"] = f"{SERVER}/{TEST_DB}"
os.environ["REDIS_URL"] = LIVE_REDIS_URL.rsplit("/", 1)[0] + "/1"
os.environ["PUBLIC_BASE_URL"] = "https://app.example.com"

from app.main import app  # noqa: E402  must see the variables above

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
        await connection.close()

    asyncio.run(recreate())
    subprocess.run(["alembic", "upgrade", "head"], check=True)


@pytest.fixture
async def client():
    async with app.router.lifespan_context(app):
        async with app.state.sessionmaker() as db:
            await db.execute(text("DELETE FROM sellers"))  # other tables cascade
            await db.execute(text("DELETE FROM events"))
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
