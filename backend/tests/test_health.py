from redis.asyncio import Redis

from app.db import make_engine, make_sessionmaker
from app.main import app

NOTHING_LISTENS = "127.0.0.1:1"


async def test_healthy(client):
    r = await client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "database": "ok", "redis": "ok"}


async def test_redis_down_returns_503(client):
    original = app.state.redis
    app.state.redis = Redis.from_url(f"redis://{NOTHING_LISTENS}/0")
    try:
        r = await client.get("/health")
    finally:
        await app.state.redis.aclose()
        app.state.redis = original
    assert r.status_code == 503
    assert r.json() == {"status": "error", "database": "ok", "redis": "error"}


async def test_database_down_returns_503(client):
    original = app.state.sessionmaker
    broken = make_engine(f"postgresql+asyncpg://x:x@{NOTHING_LISTENS}/x")
    app.state.sessionmaker = make_sessionmaker(broken)
    try:
        r = await client.get("/health")
    finally:
        app.state.sessionmaker = original
        await broken.dispose()
    assert r.status_code == 503
    assert r.json() == {"status": "error", "database": "error", "redis": "ok"}
